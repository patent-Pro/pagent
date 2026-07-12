from app.core.config import Settings
from app.graph.drafting_graph import run_patent_drafting_graph
from app.graph.drafting_state import DRAFTING_STAGE_OUTPUTS
from app.graph.node_executor import Budget, ExecutorResult
from app.orchestrator.tool_registry import ToolSpec


class EmptyOnceExecutor:
    """让指定阶段首次写空 artifact 的 fake executor。"""

    def __init__(self, empty_stage: str) -> None:
        """初始化失败阶段和调用计数。"""
        self.empty_stage = empty_stage
        self.calls: list[str] = []

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """首次写空目标 artifact,重试后写入正常内容。"""
        stage = _stage_from_prompt(sop_prompt)
        self.calls.append(stage)
        workspace = next(tool.runner for tool in tools if tool.name == "draft_workspace")
        artifact_key = DRAFTING_STAGE_OUTPUTS[stage]
        content = "" if stage == self.empty_stage and self.calls.count(stage) == 1 else _content_for(stage)
        observation = workspace.run({"action": "write", "artifact_key": artifact_key, "content": content})
        if observation.error:
            return ExecutorResult(done=False, error=observation.error)
        if stage == "markdown_merger":
            workspace.run({"action": "write", "artifact_key": "05_final/summary_report.md", "content": "生成内容"})
        return ExecutorResult(done=True, artifact_key=artifact_key)


class AlwaysEmptyExecutor:
    """让指定阶段始终写空 artifact 的 fake executor。"""

    def __init__(self, empty_stage: str) -> None:
        """初始化失败阶段和调用记录。"""
        self.empty_stage = empty_stage
        self.calls: list[str] = []

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """指定阶段写空目标 artifact,其他阶段正常执行。"""
        stage = _stage_from_prompt(sop_prompt)
        self.calls.append(stage)
        workspace = next(tool.runner for tool in tools if tool.name == "draft_workspace")
        artifact_key = DRAFTING_STAGE_OUTPUTS[stage]
        content = "" if stage == self.empty_stage else _content_for(stage)
        observation = workspace.run({"action": "write", "artifact_key": artifact_key, "content": content})
        if observation.error:
            return ExecutorResult(done=False, error=observation.error)
        if stage == "markdown_merger":
            workspace.run({"action": "write", "artifact_key": "05_final/summary_report.md", "content": "生成内容"})
        return ExecutorResult(done=True, artifact_key=artifact_key)


def test_stage_check_retries_empty_artifact_then_continues(tmp_path) -> None:
    """空 artifact 应触发阶段重试,重试成功后继续生成完整文书。"""
    settings = Settings(draft_workspace_dir=str(tmp_path), graph_stage_max_retries=1)
    executor = EmptyOnceExecutor("claims_writer")

    result = run_patent_drafting_graph(
        raw_input="一种夹爪技术方案",
        settings=settings,
        project_id="temp_case_retry",
        executor=executor,
    )

    assert result["status"] == "success"
    assert result["drafting_incomplete"] is False
    assert result["complete_patent_md"].startswith("# 完整专利文书")
    assert executor.calls.count("claims_writer") == 2
    assert "stage_retry" in [event["event"] for event in result["trace_events"]]


def test_stage_check_degrades_after_retry_limit_without_merger(tmp_path) -> None:
    """重试超限后应降级退出,不执行 merger 产出完整文书。"""
    settings = Settings(draft_workspace_dir=str(tmp_path), graph_stage_max_retries=0)
    executor = AlwaysEmptyExecutor("claims_writer")

    result = run_patent_drafting_graph(
        raw_input="一种夹爪技术方案",
        settings=settings,
        project_id="temp_case_degraded",
        executor=executor,
    )

    assert result["status"] == "success"
    assert result["drafting_incomplete"] is True
    assert result["failed_stage"] == "claims_writer"
    assert "claims_writer" in result["completed_stages"]
    assert result["complete_patent_md"] == ""
    assert "markdown_merger" not in executor.calls
    assert "drafting_degraded" in [event["event"] for event in result["trace_events"]]


def _stage_from_prompt(sop_prompt: str) -> str:
    """从测试用节点 prompt 中读取阶段名。"""
    marker = "执行 "
    start = sop_prompt.index(marker) + len(marker)
    return sop_prompt[start : sop_prompt.index(" 阶段", start)]


def _content_for(stage: str) -> str:
    """返回测试用阶段正文。"""
    return "# 完整专利文书\n\n生成内容" if stage == "markdown_merger" else "生成内容"


