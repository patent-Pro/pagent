from typing import Any

from app.core.config import Settings, get_settings
from app.graph.drafting_state import DRAFTING_STAGE_OUTPUTS, DRAFTING_STAGE_SOURCES, DraftState
from app.graph.node_executor import ExecutorResult, NodeExecutor, resolve_node_budget
from app.orchestrator.tool_registry import ToolSpec, build_drafting_langchain_tool_specs
from app.prompts.subagents.markdown_merger_prompt import build_markdown_merger_review_prompt
from app.tools.draft_workspace import DraftWorkspaceTool


class DraftingGraphNodes:
    """专利文书 StateGraph 节点集合。"""

    def __init__(self, settings: Settings | None = None, executor: NodeExecutor | None = None, llm_client: object | None = None) -> None:
        """初始化 graph 节点集合。

        Args:
            settings: 应用配置,未传入时读取全局配置。
            executor: 节点执行器,测试中可注入 fake executor。
            llm_client: 兼容旧调用签名的保留参数,LangChain 路径不使用。

        Returns:
            无返回值。
        """
        self.settings = settings or get_settings()
        self.executor = executor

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
            from app.graph.langchain_executor import LangChainAgentExecutor

            executor = LangChainAgentExecutor(self.settings)
        source_key = DRAFTING_STAGE_SOURCES[stage]
        tools = build_drafting_langchain_tool_specs(stage, settings=self.settings, project_id=state["project_id"])
        start_event = _node_event("node_start", state, stage, source_key, "running")
        if stage == "markdown_merger":
            result = self._run_markdown_merger(state, executor, tools)
        else:
            prompt = f"执行 {stage} 阶段,输入 artifact: {source_key}。"
            result = executor.run(prompt, tools, resolve_node_budget(stage, self.settings), state["project_id"])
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

    def _run_markdown_merger(self, state: DraftState, executor: NodeExecutor, tools: list[ToolSpec]) -> ExecutorResult:
        """先代码合并终稿,再执行只读评审生成报告。

        Args:
            state: 当前 graph state。
            executor: 只读评审使用的节点执行器。
            tools: markdown_merger 阶段允许使用的工具列表。

        Returns:
            markdown_merger 阶段执行结果;合并失败或评审失败时返回失败。
        """
        workspace = DraftWorkspaceTool(self.settings, project_id=state["project_id"])
        merged = workspace.run(
            {
                "action": "merge",
                "source_artifact_keys": [
                    "04_content/abstract.md",
                    "04_content/claims.md",
                    "04_content/description.md",
                    "04_content/figures.md",
                ],
                "output_artifact_key": DRAFTING_STAGE_OUTPUTS["markdown_merger"],
            }
        )
        if merged.error:
            return ExecutorResult(done=False, error=merged.error)
        prompt = build_markdown_merger_review_prompt(
            outline=_read_workspace_text(workspace, "03_outline/patent_outline.md"),
            complete_patent=_read_workspace_text(workspace, DRAFTING_STAGE_OUTPUTS["markdown_merger"]),
        )
        review = executor.run(prompt, tools, resolve_node_budget("markdown_merger", self.settings), state["project_id"])
        if not review.done:
            return review
        return ExecutorResult(done=True, artifact_key=DRAFTING_STAGE_OUTPUTS["markdown_merger"], trace_events=review.trace_events)


def _read_workspace_text(workspace: DraftWorkspaceTool, artifact_key: str) -> str:
    """读取 workspace 文本,缺失时返回空字符串。"""
    observation = workspace.run({"action": "read", "artifact_key": artifact_key})
    if observation.error or not observation.evidence:
        return ""
    return str(observation.evidence[0].get("content") or "")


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
