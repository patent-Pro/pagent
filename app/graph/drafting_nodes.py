from typing import Any

from app.core.config import Settings, get_settings
from app.graph.drafting_state import DRAFTING_STAGE_SOURCES, DraftState
from app.graph.node_executor import NodeExecutor, resolve_node_budget
from app.orchestrator.tool_registry import ToolSpec
from app.tools.llm import LLMClient
from app.tools.subagents import build_patent_drafting_subagent_specs


class DraftingGraphNodes:
    """专利文书 StateGraph 节点集合。"""

    def __init__(self, settings: Settings | None = None, executor: NodeExecutor | None = None, llm_client: LLMClient | None = None) -> None:
        """初始化 graph 节点集合。

        Args:
            settings: 应用配置,未传入时读取全局配置。
            executor: 节点执行器,测试中可注入 fake executor。
            llm_client: 可选 LLM client,用于构建子代理工具。

        Returns:
            无返回值。
        """
        self.settings = settings or get_settings()
        self.executor = executor
        self.llm_client = llm_client

    def run_stage(self, state: DraftState, stage: str) -> DraftState:
        """执行单个子代理 graph 阶段。

        Args:
            state: 当前轻量 graph state。
            stage: 子代理阶段名称。

        Returns:
            更新 artifact key 后的新 state。
        """
        executor = self.executor
        if executor is None:
            from app.graph.node_executor import BoundedReActExecutor

            executor = BoundedReActExecutor(self.settings)
        spec = self._tool_spec(stage, state["project_id"])
        source_key = DRAFTING_STAGE_SOURCES[stage]
        prompt = f"执行 {stage} 阶段,输入 artifact: {source_key}。"
        start_event = _node_event("node_start", state, stage, source_key, "running")
        result = executor.run(prompt, [spec], resolve_node_budget(stage, self.settings), state["project_id"])
        artifact_key = result.artifact_key or ""
        end_event = _node_event(
            "node_end",
            state,
            stage,
            artifact_key,
            "success" if result.done else "failed",
            result.error,
        )
        next_state: DraftState = {"trace_events": [start_event, *sanitize_trace_events(result.trace_events), end_event]}
        if not result.done:
            next_state["drafting_incomplete"] = True
        if result.artifact_key:
            next_state["artifacts"] = {stage: result.artifact_key}
        return next_state

    def _tool_spec(self, stage: str, project_id: str) -> ToolSpec:
        """读取指定阶段的子代理工具规格。"""
        specs = build_patent_drafting_subagent_specs(self.settings, llm_client=self.llm_client, project_id=project_id)
        for spec in specs:
            if spec.name == stage:
                return spec
        raise ValueError(f"unknown drafting stage: {stage}")


def sanitize_trace_events(events: list[dict]) -> list[dict]:
    """过滤节点内 trace 中可能包含正文的字段。"""
    sanitized = []
    for event in events:
        data = dict(event.get("data", {}))
        for key in ["prompt", "content", "raw_input", "api_key", "token"]:
            data.pop(key, None)
        sanitized.append({"event": str(event.get("event", "node_event")), "data": data})
    return sanitized


def _node_event(event: str, state: DraftState, stage: str, artifact_key: str, status: str, error: str | None = None) -> dict:
    """构造 graph 节点观测事件。"""
    data = {
        "stage": stage,
        "node": stage,
        "artifact_key": artifact_key,
        "status": status,
        "trace_thread_id": state["trace_thread_id"],
    }
    if error:
        data["error"] = error
    return {"event": event, "data": data}


def copy_state(state: DraftState, **updates: Any) -> DraftState:
    """复制 graph state 并应用轻量字段更新。"""
    next_state: DraftState = {
        "project_id": state["project_id"],
        "artifacts": dict(state["artifacts"]),
        "stage_retries": dict(state["stage_retries"]),
        "drafting_incomplete": state["drafting_incomplete"],
        "trace_thread_id": state["trace_thread_id"],
        "failed_stage": state.get("failed_stage"),
        "trace_events": list(state["trace_events"]),
    }
    next_state.update(updates)
    return next_state
