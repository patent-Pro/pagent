import sqlite3
from pathlib import Path
from typing import Any

from langgraph.checkpoint.memory import MemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph

from app.core.config import Settings, get_settings
from app.graph.drafting_nodes import DraftingGraphNodes
from app.graph.drafting_state import DRAFTING_ARTIFACT_FIELDS, DRAFTING_GRAPH_ORDER, DRAFTING_SOURCE_ARTIFACT_KEY, DraftState
from app.graph.stage_check import StageCheck
from app.graph.node_executor import NodeExecutor
from app.tools.draft_workspace import DraftWorkspaceTool
from app.tools.llm import LLMClient


_SQLITE_CHECKPOINT_CONNECTIONS: dict[str, sqlite3.Connection] = {}


def run_patent_drafting_graph(
    raw_input: str,
    documents: list[dict[str, Any]] | None = None,
    settings: Settings | None = None,
    project_id: str = "temp_default",
    executor: NodeExecutor | None = None,
    llm_client: LLMClient | None = None,
) -> dict[str, Any]:
    """运行 R13 线性专利文书 StateGraph。

    Args:
        raw_input: 用户输入或规范化后的技术交底内容。
        documents: 附件文档列表。
        settings: 应用配置,未传入时读取全局配置。
        project_id: 案件工作区 ID,同时作为 graph thread 语义 ID。
        executor: 可选节点执行器,测试中用于避免真实 LLM。
        llm_client: 可选 LLM client,用于子代理工具。

    Returns:
        与旧 service 兼容的 drafting 输出字典。
    """
    current_settings = settings or get_settings()
    workspace = DraftWorkspaceTool(current_settings, project_id=project_id)
    existing_output = _read_output_artifacts(workspace)
    if existing_output.get("complete_patent_md") and existing_output.get("summary_report_md"):
        return {
            "status": "success",
            **existing_output,
            "drafting_incomplete": False,
            "failed_stage": None,
            "completed_stages": [],
            "trace_events": [{"event": "drafting_graph_resumed", "data": {"project_id": project_id}}],
        }

    source = _build_source_content(raw_input, documents or [])
    written = workspace.run({"action": "write", "artifact_key": DRAFTING_SOURCE_ARTIFACT_KEY, "content": source})
    trace_events: list[dict[str, Any]] = [
        {"event": "drafting_source_written", "data": {"artifact_key": DRAFTING_SOURCE_ARTIFACT_KEY, "chars": _chars(written)}}
    ]
    if written.error:
        return {"status": "failed", "errors": [written.error], "drafting_incomplete": True, "trace_events": trace_events}

    graph = build_drafting_graph(current_settings, executor=executor, llm_client=llm_client)
    initial_state: DraftState = {
        "project_id": project_id,
        "artifacts": {},
        "stage_retries": {},
        "drafting_incomplete": False,
        "trace_thread_id": project_id,
        "failed_stage": None,
        "trace_events": [],
    }
    final_state = graph.invoke(initial_state, config={"configurable": {"thread_id": project_id}})
    output = _read_output_artifacts(workspace)
    incomplete = bool(final_state.get("drafting_incomplete")) or not output.get("complete_patent_md") or not output.get("summary_report_md")
    trace_events.extend(final_state.get("trace_events", []))
    trace_events.extend(_stage_trace_events(final_state))
    if not incomplete:
        trace_events.append(
            {
                "event": "drafting_completed",
                "data": {"trace_thread_id": project_id, "completed_stages": list(final_state.get("artifacts", {}))},
            }
        )
    return {
        "status": "success",
        **output,
        "drafting_incomplete": incomplete,
        "failed_stage": final_state.get("failed_stage"),
        "completed_stages": list(final_state.get("artifacts", {})),
        "trace_events": trace_events,
    }


def stream_patent_drafting_graph_updates(
    raw_input: str,
    documents: list[dict[str, Any]] | None = None,
    settings: Settings | None = None,
    project_id: str = "temp_default",
    executor: NodeExecutor | None = None,
    llm_client: LLMClient | None = None,
):
    """运行 drafting graph 并返回 service 可消费进度事件。"""
    result = run_patent_drafting_graph(raw_input, documents, settings, project_id, executor, llm_client)
    progress_events = {"node_start", "node_end", "stage_retry", "drafting_degraded", "drafting_completed"}
    for event in result.get("trace_events", []):
        if event.get("event") in progress_events:
            yield event


def build_drafting_graph(settings: Settings | None = None, executor: NodeExecutor | None = None, llm_client: LLMClient | None = None):
    """构建 R13 线性专利文书 StateGraph。

    Args:
        settings: 应用配置。
        executor: 可选节点执行器。
        llm_client: 可选 LLM client。

    Returns:
        已编译的 LangGraph graph。
    """
    current_settings = settings or get_settings()
    nodes = DraftingGraphNodes(current_settings, executor=executor, llm_client=llm_client)
    checks = StageCheck(current_settings)
    builder = StateGraph(DraftState)
    for stage in DRAFTING_GRAPH_ORDER:
        check_node = _check_node_name(stage)
        builder.add_node(stage, _stage_runner(nodes, stage))
        builder.add_node(check_node, _check_runner(checks, stage))
        builder.add_edge(stage, check_node)
    builder.set_entry_point(DRAFTING_GRAPH_ORDER[0])
    if current_settings.graph_parallel:
        builder.add_node("parallel_start", _identity_runner)
        builder.add_node("diagram_generator_ready", _identity_runner)
        builder.add_node("abstract_writer_ready", _identity_runner)
        _add_parallel_edges(builder, checks)
    else:
        _add_sequential_edges(builder, checks)
    return builder.compile(checkpointer=_build_checkpointer(current_settings))


def _build_checkpointer(settings: Settings):
    """根据配置构造 LangGraph checkpointer。"""
    if not settings.graph_checkpoint_dir:
        return MemorySaver()
    checkpoint_dir = Path(settings.graph_checkpoint_dir)
    checkpoint_dir.mkdir(parents=True, exist_ok=True)
    db_path = checkpoint_dir / "drafting_graph.sqlite"
    key = str(db_path.resolve())
    connection = _SQLITE_CHECKPOINT_CONNECTIONS.get(key)
    if connection is None:
        connection = sqlite3.connect(key, check_same_thread=False)
        _SQLITE_CHECKPOINT_CONNECTIONS[key] = connection
    return SqliteSaver(connection)


def _add_sequential_edges(builder: StateGraph, checks: StageCheck) -> None:
    """按配置关闭并行时添加顺序阶段边。"""
    for current, next_stage in zip(DRAFTING_GRAPH_ORDER, DRAFTING_GRAPH_ORDER[1:]):
        builder.add_conditional_edges(
            _check_node_name(current),
            _route_runner(checks, current),
            {"retry": current, "continue": next_stage, "degrade": END},
        )
    builder.add_conditional_edges(
        _check_node_name(DRAFTING_GRAPH_ORDER[-1]),
        _route_runner(checks, DRAFTING_GRAPH_ORDER[-1]),
        {"retry": DRAFTING_GRAPH_ORDER[-1], "continue": END, "degrade": END},
    )


def _add_parallel_edges(builder: StateGraph, checks: StageCheck) -> None:
    """添加附图和摘要并行生成后的 fan-in 边。"""
    sequential_pairs = [
        ("input_parser", "patent_searcher"),
        ("patent_searcher", "outline_generator"),
        ("outline_generator", "claims_writer"),
        ("claims_writer", "description_writer_part1"),
        ("description_writer_part1", "description_writer_part2"),
    ]
    for current, next_stage in sequential_pairs:
        builder.add_conditional_edges(
            _check_node_name(current),
            _route_runner(checks, current),
            {"retry": current, "continue": next_stage, "degrade": END},
        )
    builder.add_conditional_edges(
        _check_node_name("description_writer_part2"),
        _route_runner(checks, "description_writer_part2"),
        {"retry": "description_writer_part2", "continue": "parallel_start", "degrade": END},
    )
    builder.add_edge("parallel_start", "diagram_generator")
    builder.add_edge("parallel_start", "abstract_writer")
    builder.add_conditional_edges(
        _check_node_name("diagram_generator"),
        _route_runner(checks, "diagram_generator"),
        {"retry": "diagram_generator", "continue": "diagram_generator_ready", "degrade": END},
    )
    builder.add_conditional_edges(
        _check_node_name("abstract_writer"),
        _route_runner(checks, "abstract_writer"),
        {"retry": "abstract_writer", "continue": "abstract_writer_ready", "degrade": END},
    )
    builder.add_edge("diagram_generator_ready", "markdown_merger")
    builder.add_edge("abstract_writer_ready", "markdown_merger")
    builder.add_conditional_edges(
        _check_node_name("markdown_merger"),
        _route_runner(checks, "markdown_merger"),
        {"retry": "markdown_merger", "continue": END, "degrade": END},
    )


def _identity_runner(state: DraftState) -> DraftState:
    """原样传递 state,用于并行 fan-out / fan-in 占位节点。"""
    return state


def _stage_runner(nodes: DraftingGraphNodes, stage: str):
    """生成指定阶段的 graph node callable。"""

    def run(state: DraftState) -> DraftState:
        """执行单个 graph 阶段。"""
        return nodes.run_stage(state, stage)

    return run


def _check_runner(checks: StageCheck, stage: str):
    """生成指定阶段的 artifact 检查 callable。"""

    def run(state: DraftState) -> DraftState:
        """执行单个阶段产物检查。"""
        return checks.check(state, stage)

    return run


def _route_runner(checks: StageCheck, stage: str):
    """生成指定阶段检查后的路由 callable。"""

    def route(state: DraftState) -> str:
        """返回 retry / continue / degrade 路由。"""
        return checks.route(state, stage)

    return route


def _check_node_name(stage: str) -> str:
    """返回阶段检查节点名称。"""
    return f"{stage}_check"


def _build_source_content(raw_input: str, documents: list[dict[str, Any]]) -> str:
    """拼接用户输入和附件正文为 source artifact。"""
    parts = [raw_input]
    for document in documents:
        text = str(document.get("text") or "").strip()
        if text:
            parts.append(text)
    return "\n\n".join(part for part in parts if part.strip())


def _read_output_artifacts(workspace: DraftWorkspaceTool) -> dict[str, str]:
    """读取 graph 最终 artifact 并转换为旧输出字段。"""
    output: dict[str, str] = {}
    for artifact_key, field_name in DRAFTING_ARTIFACT_FIELDS.items():
        observation = workspace.run({"action": "read", "artifact_key": artifact_key})
        output[field_name] = "" if observation.error or not observation.evidence else str(observation.evidence[0].get("content") or "")
    return output


def _stage_trace_events(state: dict[str, Any]) -> list[dict[str, Any]]:
    """根据最终 state 生成不含正文的阶段 trace。"""
    return [
        {"event": "drafting_graph_stage_completed", "data": {"stage": stage, "artifact_key": artifact_key}}
        for stage, artifact_key in state.get("artifacts", {}).items()
    ]


def _chars(observation: Any) -> int:
    """从 workspace observation 中读取字符数。"""
    if not getattr(observation, "evidence", None):
        return 0
    return int(observation.evidence[0].get("chars") or 0)
