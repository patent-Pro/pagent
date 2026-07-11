from app.core.config import Settings
from app.graph.drafting_graph import run_patent_drafting_graph
from app.graph.node_executor import Budget, ExecutorResult
from app.orchestrator.tool_registry import ToolSpec


class RecordingExecutor:
    """记录 graph 阶段调用的 fake executor。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.calls: list[str] = []

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """调用子代理工具并记录阶段名。"""
        tool_name = tools[0].name
        self.calls.append(tool_name)
        observation = tools[0].runner.run({"source_artifact_key": _source_for(tool_name)})
        if observation.error:
            return ExecutorResult(done=False, error=observation.error)
        return ExecutorResult(done=True, artifact_key=observation.evidence[0]["artifact_key"])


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
