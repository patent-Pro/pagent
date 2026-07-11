from app.core.config import Settings
from app.graph.drafting_graph import run_patent_drafting_graph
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
        tool_name = tools[0].name
        self.calls.append(tool_name)
        source_key = _source_for(tool_name)
        if tool_name == self.empty_stage and self.calls.count(tool_name) == 1:
            observation = tools[0].runner.workspace.run({"action": "write", "artifact_key": _output_for(tool_name), "content": ""})
        else:
            observation = tools[0].runner.run({"source_artifact_key": source_key})
        if observation.error:
            return ExecutorResult(done=False, error=observation.error)
        return ExecutorResult(done=True, artifact_key=observation.evidence[0]["artifact_key"])


class AlwaysEmptyExecutor:
    """让指定阶段始终写空 artifact 的 fake executor。"""

    def __init__(self, empty_stage: str) -> None:
        """初始化失败阶段和调用记录。"""
        self.empty_stage = empty_stage
        self.calls: list[str] = []

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """指定阶段写空目标 artifact,其他阶段正常执行。"""
        tool_name = tools[0].name
        self.calls.append(tool_name)
        source_key = _source_for(tool_name)
        if tool_name == self.empty_stage:
            observation = tools[0].runner.workspace.run({"action": "write", "artifact_key": _output_for(tool_name), "content": ""})
        else:
            observation = tools[0].runner.run({"source_artifact_key": source_key})
        if observation.error:
            return ExecutorResult(done=False, error=observation.error)
        return ExecutorResult(done=True, artifact_key=observation.evidence[0]["artifact_key"])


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


def _output_for(tool_name: str) -> str:
    """返回测试用阶段输出 artifact。"""
    return {
        "input_parser": "01_input/parsed_info.json",
        "patent_searcher": "02_research/prior_art_analysis.md",
        "outline_generator": "03_outline/patent_outline.md",
        "claims_writer": "04_content/claims.md",
        "description_writer_part1": "04_content/description.md",
        "description_writer_part2": "04_content/description.md",
        "diagram_generator": "04_content/figures.md",
        "abstract_writer": "04_content/abstract.md",
        "markdown_merger": "05_final/complete_patent.md",
    }[tool_name]
