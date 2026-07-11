from typing import TypedDict


DRAFTING_SOURCE_ARTIFACT_KEY = "01_input/raw_document.md"
DRAFTING_GRAPH_ORDER = [
    "input_parser",
    "patent_searcher",
    "outline_generator",
    "claims_writer",
    "description_writer_part1",
    "description_writer_part2",
    "diagram_generator",
    "abstract_writer",
    "markdown_merger",
]
DRAFTING_STAGE_OUTPUTS: dict[str, str] = {
    "input_parser": "01_input/parsed_info.json",
    "patent_searcher": "02_research/prior_art_analysis.md",
    "outline_generator": "03_outline/patent_outline.md",
    "claims_writer": "04_content/claims.md",
    "description_writer_part1": "04_content/description.md",
    "description_writer_part2": "04_content/description.md",
    "diagram_generator": "04_content/figures.md",
    "abstract_writer": "04_content/abstract.md",
    "markdown_merger": "05_final/complete_patent.md",
}
DRAFTING_STAGE_SOURCES: dict[str, str] = {
    "input_parser": DRAFTING_SOURCE_ARTIFACT_KEY,
    "patent_searcher": "01_input/parsed_info.json",
    "outline_generator": "01_input/parsed_info.json",
    "claims_writer": "03_outline/patent_outline.md",
    "description_writer_part1": "04_content/claims.md",
    "description_writer_part2": "04_content/description.md",
    "diagram_generator": "04_content/description.md",
    "abstract_writer": "04_content/description.md",
    "markdown_merger": "03_outline/patent_outline.md",
}
DRAFTING_ARTIFACT_FIELDS: dict[str, str] = {
    "01_input/parsed_info.json": "input_points_md",
    "02_research/prior_art_analysis.md": "prior_art_md",
    "03_outline/patent_outline.md": "outline_md",
    "04_content/abstract.md": "abstract_md",
    "04_content/claims.md": "claims_md",
    "04_content/description.md": "description_md",
    "04_content/figures.md": "figures_md",
    "05_final/complete_patent.md": "complete_patent_md",
    "05_final/summary_report.md": "summary_report_md",
}


class DraftState(TypedDict):
    """专利文书 graph 轻量状态。

    Args:
        project_id: 案件工作区 ID。
        artifacts: 阶段名到 artifact key 的映射。
        stage_retries: 阶段名到重试次数的映射。
        drafting_incomplete: 是否进入未完成降级状态。
        trace_thread_id: 观测性关联 ID。
        failed_stage: 降级退出时的失败阶段。
        trace_events: graph 内部脱敏事件。

    Returns:
        只包含 artifact key 和控制字段的 graph state。
    """

    project_id: str
    artifacts: dict[str, str]
    stage_retries: dict[str, int]
    drafting_incomplete: bool
    trace_thread_id: str
    failed_stage: str | None
    trace_events: list[dict]
