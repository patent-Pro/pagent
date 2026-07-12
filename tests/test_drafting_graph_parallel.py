from app.core.config import Settings
from app.graph.drafting_graph import run_patent_drafting_graph
from app.graph.drafting_state import DRAFTING_STAGE_OUTPUTS
from app.graph.node_executor import Budget, ExecutorResult
from app.orchestrator.tool_registry import ToolSpec


class RecordingExecutor:
    """记录 graph 阶段调用的 fake executor。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.calls: list[str] = []

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """按 prompt 中的阶段名写入目标 artifact 并记录调用。"""
        stage = _stage_from_prompt(sop_prompt)
        self.calls.append(stage)
        workspace = next(tool.runner for tool in tools if tool.name == "draft_workspace")
        artifact_key = DRAFTING_STAGE_OUTPUTS[stage]
        content = "# 完整专利文书\n\n生成内容" if stage == "markdown_merger" else "生成内容"
        written = workspace.run({"action": "write", "artifact_key": artifact_key, "content": content})
        if written.error:
            return ExecutorResult(done=False, error=written.error)
        if stage == "markdown_merger":
            workspace.run({"action": "write", "artifact_key": "05_final/summary_report.md", "content": "生成内容"})
        return ExecutorResult(done=True, artifact_key=artifact_key)


def test_parallel_branch_fans_in_before_merger(tmp_path) -> None:
    """并行 graph 应在附图和摘要均完成后再执行 merger。"""
    settings = Settings(draft_workspace_dir=str(tmp_path), graph_parallel=True)
    executor = RecordingExecutor()

    result = run_patent_drafting_graph(
        raw_input="一种夹爪技术方案",
        settings=settings,
        project_id="temp_case_parallel",
        executor=executor,
    )

    assert result["status"] == "success"
    assert result["drafting_incomplete"] is False
    assert result["figures_md"]
    assert result["abstract_md"]
    assert result["complete_patent_md"].startswith("# 完整专利文书")
    merger_index = executor.calls.index("markdown_merger")
    assert executor.calls.index("diagram_generator") < merger_index
    assert executor.calls.index("abstract_writer") < merger_index


def test_parallel_and_sequential_modes_return_same_artifact_fields(tmp_path) -> None:
    """并行和顺序退化应返回同一组最终 artifact 字段。"""
    parallel = run_patent_drafting_graph(
        raw_input="一种夹爪技术方案",
        settings=Settings(draft_workspace_dir=str(tmp_path / "parallel"), graph_parallel=True),
        project_id="temp_case_parallel_same",
        executor=RecordingExecutor(),
    )
    sequential = run_patent_drafting_graph(
        raw_input="一种夹爪技术方案",
        settings=Settings(draft_workspace_dir=str(tmp_path / "sequential"), graph_parallel=False),
        project_id="temp_case_sequential_same",
        executor=RecordingExecutor(),
    )

    fields = [
        "input_points_md",
        "prior_art_md",
        "outline_md",
        "abstract_md",
        "claims_md",
        "description_md",
        "figures_md",
        "complete_patent_md",
        "summary_report_md",
    ]
    assert {field for field in fields if parallel[field]} == set(fields)
    assert {field for field in fields if sequential[field]} == set(fields)


def _stage_from_prompt(sop_prompt: str) -> str:
    """从测试用节点 prompt 中读取阶段名。"""
    marker = "执行 "
    start = sop_prompt.index(marker) + len(marker)
    return sop_prompt[start : sop_prompt.index(" 阶段", start)]
