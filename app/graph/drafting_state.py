from typing import Annotated, TypedDict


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


def merge_dict(left: dict | None, right: dict | None) -> dict:
    """合并并行分支写入的字典 state。"""
    merged = dict(left or {})
    merged.update(right or {})
    return merged


def merge_list(left: list | None, right: list | None) -> list:
    """合并并行分支写入的列表 state。"""
    return [*(left or []), *(right or [])]


def keep_value(left, right):
    """并行分支写入相同控制字段时保留最新有效值。"""
    return left if right is None else right


def merge_bool(left: bool | None, right: bool | None) -> bool:
    """合并并行分支布尔状态。"""
    return bool(left) or bool(right)


class DraftState(TypedDict, total=False):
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

    project_id: Annotated[str, keep_value]
    artifacts: Annotated[dict[str, str], merge_dict]
    stage_retries: Annotated[dict[str, int], merge_dict]
    drafting_incomplete: Annotated[bool, merge_bool]
    trace_thread_id: Annotated[str, keep_value]
    failed_stage: Annotated[str | None, keep_value]
    trace_events: Annotated[list[dict], merge_list]
