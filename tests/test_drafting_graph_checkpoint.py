import sqlite3

from app.core.config import Settings
from app.graph.drafting_graph import run_patent_drafting_graph
from app.graph.node_executor import Budget, ExecutorResult
from app.orchestrator.tool_registry import ToolSpec


class CountingExecutor:
    """记录 graph 阶段执行次数的 fake executor。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.calls: list[str] = []

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """执行子代理并记录阶段名。"""
        tool_name = tools[0].name
        self.calls.append(tool_name)
        observation = tools[0].runner.run({"source_artifact_key": _source_for(tool_name)})
        if observation.error:
            return ExecutorResult(done=False, error=observation.error)
        return ExecutorResult(done=True, artifact_key=observation.evidence[0]["artifact_key"])


def test_sqlite_checkpoint_resume_skips_existing_project_artifacts(tmp_path) -> None:
    """同一 project_id 续跑时应复用已完成 workspace 产物,不重复执行节点。"""
    settings = Settings(draft_workspace_dir=str(tmp_path / "drafts"), graph_checkpoint_dir=str(tmp_path / "checkpoints"))
    first = CountingExecutor()
    second = CountingExecutor()

    first_result = run_patent_drafting_graph("一种夹爪技术方案", settings=settings, project_id="temp_case_resume", executor=first)
    second_result = run_patent_drafting_graph("一种夹爪技术方案", settings=settings, project_id="temp_case_resume", executor=second)

    assert first_result["complete_patent_md"]
    assert second_result["complete_patent_md"] == first_result["complete_patent_md"]
    assert first.calls
    assert second.calls == []
    assert (tmp_path / "checkpoints" / "drafting_graph.sqlite").exists()


def test_checkpoint_state_keeps_artifact_keys_not_long_content(tmp_path) -> None:
    """checkpoint state 应只保存 artifact key,不保存交底正文。"""
    settings = Settings(draft_workspace_dir=str(tmp_path / "drafts"), graph_checkpoint_dir=str(tmp_path / "checkpoints"))

    run_patent_drafting_graph("敏感交底正文", settings=settings, project_id="temp_case_state", executor=CountingExecutor())

    db_path = tmp_path / "checkpoints" / "drafting_graph.sqlite"
    with sqlite3.connect(db_path) as conn:
        rows = conn.execute("select checkpoint from checkpoints").fetchall()
    checkpoint_blob = b"".join(row[0] for row in rows)
    assert "敏感交底正文".encode("utf-8") not in checkpoint_blob
    assert b"artifact" in checkpoint_blob or b"artifacts" in checkpoint_blob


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
