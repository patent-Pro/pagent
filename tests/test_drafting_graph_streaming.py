from app.core.config import Settings
from app.graph import drafting_graph
from app.graph.drafting_graph import stream_patent_drafting_graph_updates
from app.graph.drafting_state import DRAFTING_STAGE_OUTPUTS
from app.graph.node_executor import Budget, ExecutorResult
from app.orchestrator.tool_registry import ToolSpec


class StreamingExecutor:
    """记录流式 graph 节点调用并写入测试 artifact。"""

    def __init__(self, fail_stage: str | None = None) -> None:
        """初始化 fake executor。

        Args:
            fail_stage: 指定返回失败的阶段名。

        Returns:
            无返回值。
        """
        self.fail_stage = fail_stage
        self.calls: list[str] = []

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """写入当前阶段 artifact 并返回执行结果。"""
        stage = _stage_from_prompt(sop_prompt)
        self.calls.append(stage)
        if stage == self.fail_stage:
            return ExecutorResult(done=False, error="scripted_failure")
        workspace = next(tool.runner for tool in tools if tool.name == "draft_workspace")
        artifact_key = DRAFTING_STAGE_OUTPUTS[stage]
        content = "# 完整专利文书\n\n生成内容" if stage == "markdown_merger" else "生成内容"
        written = workspace.run({"action": "write", "artifact_key": artifact_key, "content": content})
        if written.error:
            return ExecutorResult(done=False, error=written.error)
        if stage == "markdown_merger":
            workspace.run({"action": "write", "artifact_key": "05_final/summary_report.md", "content": "生成内容"})
        return ExecutorResult(done=True, artifact_key=artifact_key)


class ExplodingGraph:
    """测试用异常 graph。"""

    async def astream(self, initial_state: dict, config: dict, stream_mode: str):
        """记录真实 astream 参数后抛出异常。"""
        assert stream_mode == "updates"
        assert config == {"configurable": {"thread_id": "temp_case_stream_error"}}
        raise RuntimeError("boom")
        yield initial_state


class RecordingGraph:
    """记录 astream 调用参数的 fake graph。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.calls: list[dict] = []

    async def astream(self, initial_state: dict, config: dict, stream_mode: str):
        """记录 astream 参数并返回单个节点更新。"""
        self.calls.append({"initial_state": initial_state, "config": config, "stream_mode": stream_mode})
        yield {"input_parser": {"trace_events": [{"event": "node_start", "data": {"stage": "input_parser"}}]}}


def test_stream_events_arrive_before_graph_finishes(tmp_path) -> None:
    """streaming 应在 graph 执行过程中产出事件,不是完成后回放 trace。"""
    executor = StreamingExecutor()
    event_iter = stream_patent_drafting_graph_updates(
        raw_input="一种夹爪技术方案",
        settings=Settings(draft_workspace_dir=str(tmp_path), graph_parallel=False),
        project_id="temp_case_stream_live",
        executor=executor,
    )

    first = next(event_iter)

    assert first["event"] == "node_start"
    assert first["data"]["stage"] == "input_parser"
    assert executor.calls == ["input_parser"]
    remaining = list(event_iter)
    assert any(event["event"] == "node_end" and event["data"]["stage"] == "markdown_merger" for event in remaining)
    assert remaining[-1]["event"] == "drafting_completed"


def test_stream_parallel_branch_updates_before_merger(tmp_path) -> None:
    """并行分支应在 merger 前分别流出 diagram 和 abstract 更新。"""
    events = list(
        stream_patent_drafting_graph_updates(
            raw_input="一种夹爪技术方案",
            settings=Settings(draft_workspace_dir=str(tmp_path), graph_parallel=True),
            project_id="temp_case_stream_parallel",
            executor=StreamingExecutor(),
        )
    )
    stages = [event["data"].get("stage") for event in events if event["event"] == "node_end"]

    merger_index = stages.index("markdown_merger")
    assert stages.index("diagram_generator") < merger_index
    assert stages.index("abstract_writer") < merger_index


def test_stream_yields_degrade_event_on_stage_failure(tmp_path) -> None:
    """节点失败且重试耗尽时 streaming 应产出降级事件。"""
    events = list(
        stream_patent_drafting_graph_updates(
            raw_input="一种夹爪技术方案",
            settings=Settings(draft_workspace_dir=str(tmp_path), graph_stage_max_retries=0),
            project_id="temp_case_stream_degrade",
            executor=StreamingExecutor(fail_stage="claims_writer"),
        )
    )

    assert any(event["event"] == "drafting_degraded" and event["data"]["stage"] == "claims_writer" for event in events)


def test_stream_yields_failed_event_on_graph_exception(monkeypatch, tmp_path) -> None:
    """graph astream 抛异常时 streaming 应产出稳定失败事件。"""
    monkeypatch.setattr(drafting_graph, "build_drafting_graph", lambda *args, **kwargs: ExplodingGraph())

    events = list(
        stream_patent_drafting_graph_updates(
            raw_input="一种夹爪技术方案",
            settings=Settings(draft_workspace_dir=str(tmp_path)),
            project_id="temp_case_stream_error",
            executor=StreamingExecutor(),
        )
    )

    assert events[-1] == {"event": "drafting_failed", "data": {"trace_thread_id": "temp_case_stream_error", "error": "RuntimeError"}}


def test_stream_passes_checkpoint_thread_config(monkeypatch, tmp_path) -> None:
    """streaming 应把 project_id 作为 checkpoint thread_id 传给 astream。"""
    graph = RecordingGraph()
    monkeypatch.setattr(drafting_graph, "build_drafting_graph", lambda *args, **kwargs: graph)

    events = list(
        stream_patent_drafting_graph_updates(
            raw_input="一种夹爪技术方案",
            settings=Settings(draft_workspace_dir=str(tmp_path), graph_checkpoint_dir=str(tmp_path / "checkpoints")),
            project_id="temp_case_stream_checkpoint",
            executor=StreamingExecutor(),
        )
    )

    assert events == [{"event": "node_start", "data": {"stage": "input_parser"}}]
    assert graph.calls[0]["stream_mode"] == "updates"
    assert graph.calls[0]["config"] == {"configurable": {"thread_id": "temp_case_stream_checkpoint"}}


def _stage_from_prompt(sop_prompt: str) -> str:
    """从测试用节点 prompt 中读取阶段名。"""
    marker = "执行 "
    start = sop_prompt.index(marker) + len(marker)
    return sop_prompt[start : sop_prompt.index(" 阶段", start)]
