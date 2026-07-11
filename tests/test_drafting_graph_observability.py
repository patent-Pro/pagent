from app.core.config import Settings
from app.graph.drafting_graph import run_patent_drafting_graph, stream_patent_drafting_graph_updates
from app.graph.node_executor import Budget, ExecutorResult
from app.orchestrator.tool_registry import ToolSpec


class RecordingExecutor:
    """记录并执行子代理的 fake executor。"""

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """执行单个子代理并附带节点内 trace。"""
        tool_name = tools[0].name
        observation = tools[0].runner.run({"source_artifact_key": _source_for(tool_name)})
        if observation.error:
            return ExecutorResult(done=False, error=observation.error)
        return ExecutorResult(
            done=True,
            artifact_key=observation.evidence[0]["artifact_key"],
            trace_events=[{"event": "react_step", "data": {"stage": tool_name, "prompt": "敏感正文不应输出"}}],
        )


def test_drafting_graph_emits_sanitized_node_events(tmp_path) -> None:
    """drafting graph trace 应包含节点事件且不泄露正文。"""
    result = run_patent_drafting_graph(
        raw_input="敏感交底正文",
        settings=Settings(draft_workspace_dir=str(tmp_path), graph_parallel=False),
        project_id="temp_case_obs",
        executor=RecordingExecutor(),
    )

    events = result["trace_events"]
    event_names = [event["event"] for event in events]
    assert "node_start" in event_names
    assert "node_end" in event_names
    assert "drafting_completed" in event_names
    node_end = next(event for event in events if event["event"] == "node_end" and event["data"]["stage"] == "markdown_merger")
    assert node_end["data"]["status"] == "success"
    assert node_end["data"]["trace_thread_id"] == "temp_case_obs"
    trace_text = str(events)
    assert "敏感交底正文" not in trace_text
    assert "敏感正文不应输出" not in trace_text
    assert "api_key" not in trace_text.lower()
    assert "token" not in trace_text.lower()


def test_stream_patent_drafting_graph_updates_returns_progress_events(tmp_path) -> None:
    """updates 转换层应返回 service 可消费的逐节点进度事件。"""
    events = list(
        stream_patent_drafting_graph_updates(
            raw_input="一种夹爪技术方案",
            settings=Settings(draft_workspace_dir=str(tmp_path), graph_parallel=False),
            project_id="temp_case_updates",
            executor=RecordingExecutor(),
        )
    )

    assert events[0]["event"] == "node_start"
    assert any(event["event"] == "node_end" and event["data"]["stage"] == "markdown_merger" for event in events)
    assert events[-1]["event"] == "drafting_completed"


def _source_for(tool_name: str) -> str:
    """返回测试用阶段输入 artifact。"""
    return {
        "input_parser": "01_input/raw_document.md",
        "patent_searcher": "01_input/parsed_info.json",
        "outline_generator": "01_input/parsed_info.json",
        "claims_writer": "03_outline/patent_outline.md",
        "description_writer_part1": "04_content/claims.md",
        "description_writer_part2": "04_content/description.md",
        "diagram_generator": "04_content/description.md",
        "abstract_writer": "04_content/description.md",
        "markdown_merger": "03_outline/patent_outline.md",
    }[tool_name]
