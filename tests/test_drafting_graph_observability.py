from app.core.config import Settings
from app.graph.drafting_graph import run_patent_drafting_graph, stream_patent_drafting_graph_updates
from app.graph.drafting_state import DRAFTING_STAGE_OUTPUTS
from app.graph.node_executor import Budget, ExecutorResult
from app.orchestrator.tool_registry import ToolSpec


class RecordingExecutor:
    """记录并执行子代理的 fake executor。"""

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """执行单个节点并附带节点内 trace。"""
        stage = _stage_from_prompt(sop_prompt)
        workspace = next(tool.runner for tool in tools if tool.name == "draft_workspace")
        artifact_key = DRAFTING_STAGE_OUTPUTS[stage]
        content = "# 完整专利文书\n\n生成内容" if stage == "markdown_merger" else "生成内容"
        observation = workspace.run({"action": "write", "artifact_key": artifact_key, "content": content})
        if observation.error:
            return ExecutorResult(done=False, error=observation.error)
        if stage == "markdown_merger":
            workspace.run({"action": "write", "artifact_key": "05_final/summary_report.md", "content": "生成内容"})
        return ExecutorResult(
            done=True,
            artifact_key=artifact_key,
            trace_events=[{"event": "react_step", "data": {"stage": stage, "prompt": "敏感正文不应输出"}}],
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


def _stage_from_prompt(sop_prompt: str) -> str:
    """从测试用节点 prompt 中读取阶段名。"""
    marker = "执行 "
    start = sop_prompt.index(marker) + len(marker)
    return sop_prompt[start : sop_prompt.index(" 阶段", start)]
