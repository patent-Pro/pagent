from typing import Any

from langgraph.graph import END, StateGraph

from app.core.config import Settings, get_settings
from app.graph.drafting_nodes import DraftingGraphNodes
from app.graph.drafting_state import DRAFTING_ARTIFACT_FIELDS, DRAFTING_GRAPH_ORDER, DRAFTING_SOURCE_ARTIFACT_KEY, DraftState
from app.graph.node_executor import NodeExecutor
from app.tools.draft_workspace import DraftWorkspaceTool
from app.tools.llm import LLMClient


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
    }
    final_state = graph.invoke(initial_state, config={"configurable": {"thread_id": project_id}})
    output = _read_output_artifacts(workspace)
    incomplete = bool(final_state.get("drafting_incomplete")) or not output.get("complete_patent_md") or not output.get("summary_report_md")
    trace_events.extend(_stage_trace_events(final_state))
    return {"status": "success", **output, "drafting_incomplete": incomplete, "trace_events": trace_events}


def build_drafting_graph(settings: Settings | None = None, executor: NodeExecutor | None = None, llm_client: LLMClient | None = None):
    """构建 R13 线性专利文书 StateGraph。

    Args:
        settings: 应用配置。
        executor: 可选节点执行器。
        llm_client: 可选 LLM client。

    Returns:
        已编译的 LangGraph graph。
    """
    nodes = DraftingGraphNodes(settings, executor=executor, llm_client=llm_client)
    builder = StateGraph(DraftState)
    for stage in DRAFTING_GRAPH_ORDER:
        builder.add_node(stage, _stage_runner(nodes, stage))
    builder.set_entry_point(DRAFTING_GRAPH_ORDER[0])
    for current, next_stage in zip(DRAFTING_GRAPH_ORDER, DRAFTING_GRAPH_ORDER[1:]):
        builder.add_edge(current, next_stage)
    builder.add_edge(DRAFTING_GRAPH_ORDER[-1], END)
    return builder.compile()


def _stage_runner(nodes: DraftingGraphNodes, stage: str):
    """生成指定阶段的 graph node callable。"""

    def run(state: DraftState) -> DraftState:
        """执行单个 graph 阶段。"""
        return nodes.run_stage(state, stage)

    return run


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
