from dataclasses import dataclass, field
from typing import Any, Protocol

from app.core.config import Settings, get_settings
from app.orchestrator.react_loop import BoundedReActLoop, ReActBudget
from app.orchestrator.react_policy import HeuristicReActPolicy, ReActDecision, ReflectResult, ToolCard
from app.orchestrator.tool_registry import ToolSpec


@dataclass(frozen=True)
class Budget:
    """graph 节点内执行预算。

    Args:
        max_steps: 节点内最多 ReAct 步数。
        token_budget: 节点内 evidence token 预算。
        timeout_seconds: 节点内执行超时时间。

    Returns:
        供 NodeExecutor 使用的预算对象。
    """

    max_steps: int
    token_budget: int
    timeout_seconds: int


@dataclass(frozen=True)
class ExecutorResult:
    """graph 节点执行结果。

    Args:
        done: 节点是否成功收敛。
        artifact_key: 成功时产出的 artifact key。
        error: 失败原因,成功时为空。
        trace_events: 执行过程中产生的脱敏 trace。

    Returns:
        graph node 可消费的轻量执行结果。
    """

    done: bool
    artifact_key: str | None = None
    error: str | None = None
    trace_events: list[dict] = field(default_factory=list)


class NodeExecutor(Protocol):
    """graph 节点执行器协议。"""

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """执行单个 graph 节点。

        Args:
            sop_prompt: 当前子代理 SOP Prompt 或任务描述。
            tools: 当前节点允许使用的工具规格列表。
            budget: 节点内执行预算。
            project_id: 当前案件工作区 ID。

        Returns:
            不含长正文的执行结果。
        """
        ...


class BoundedReActExecutor:
    """基于现有 bounded ReAct 主循环的节点执行器。"""

    def __init__(self, settings: Settings | None = None) -> None:
        """初始化执行器。

        Args:
            settings: 应用配置,未传入时读取全局配置。

        Returns:
            无返回值。
        """
        self.settings = settings or get_settings()

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """执行受限 ReAct 节点。

        Args:
            sop_prompt: 节点任务 Prompt。
            tools: 当前节点工具白名单。
            budget: 节点预算。
            project_id: 案件工作区 ID,用于 trace 关联。

        Returns:
            执行结果;预算耗尽或工具不可用时返回失败,不抛裸异常。
        """
        allowed_tools = [tool.name for tool in tools if tool.enabled]
        if budget.max_steps <= 0:
            return ExecutorResult(done=False, error="max_steps")
        if budget.token_budget <= 0:
            return ExecutorResult(done=False, error="token_budget")
        if budget.timeout_seconds <= 0:
            return ExecutorResult(done=False, error="timeout")
        if not allowed_tools:
            return ExecutorResult(done=False, error="tool_unavailable")
        loop = BoundedReActLoop(
            tools={tool.name: tool.runner for tool in tools if tool.enabled},
            budget=ReActBudget(max_steps=budget.max_steps, token_budget=budget.token_budget, timeout_seconds=budget.timeout_seconds),
            node_name=f"drafting_graph.{project_id}",
            policy=SourceArtifactPolicy(),
            heuristic_policy=SourceArtifactPolicy(),
            tool_cards=[ToolCard(name=tool.name, description=tool.description, input_schema=tool.input_schema or {}) for tool in tools if tool.enabled],
            settings=self.settings,
        )
        outcome = loop.run(sop_prompt, allowed_tools)
        artifact_key = _artifact_key_from_evidence(outcome.evidence)
        done = bool(artifact_key) and outcome.reason not in {"max_steps", "token_budget", "timeout", "tool_unavailable"}
        return ExecutorResult(done=done, artifact_key=artifact_key, error=None if done else outcome.reason, trace_events=outcome.trace_events)


class SourceArtifactPolicy(HeuristicReActPolicy):
    """为 drafting 子代理生成 artifact key 输入的确定性策略。"""

    def decide(
        self,
        task_input: str,
        allowed_tools: list[ToolCard],
        scratchpad: list[dict[str, Any]],
        step_index: int,
        max_steps: int,
    ) -> ReActDecision:
        """根据节点任务中的 artifact key 构造子代理工具输入。

        Args:
            task_input: 节点任务描述,包含输入 artifact key。
            allowed_tools: 当前节点允许调用的工具卡片。
            scratchpad: 历史执行记录,当前策略不依赖。
            step_index: 当前步序号。
            max_steps: 当前主循环最大步数,本策略不依赖。

        Returns:
            使用 `source_artifact_key` 调用当前子代理的决策。
        """
        if not allowed_tools:
            return ReActDecision(thought="无可用工具", action=None, tool_input={}, stop=True)
        tool = allowed_tools[min(step_index, len(allowed_tools) - 1)]
        return ReActDecision(
            thought="使用 artifact key 调用 drafting 子代理",
            action=tool.name,
            tool_input={"source_artifact_key": _source_artifact_key_from_prompt(task_input), "step_index": step_index},
            stop=False,
        )

    def reflect(
        self,
        task_input: str,
        observation_digest: dict[str, Any],
        scratchpad: list[dict[str, Any]],
        step_index: int,
    ) -> ReflectResult:
        """子代理产生 artifact evidence 后即视为当前节点完成。"""
        has_evidence = int(observation_digest.get("evidence_count") or 0) > 0
        has_error = bool(observation_digest.get("error"))
        return ReflectResult(
            sufficient=has_evidence and not has_error,
            reason="已产出 artifact" if has_evidence else "未产出 artifact",
            next_query_hint=None,
        )


def parse_node_step_overrides(raw_value: str) -> dict[str, int]:
    """解析节点步数预算覆写配置。

    Args:
        raw_value: 形如 `node=12,other=0` 的配置字符串。

    Returns:
        节点名到步数的映射;无效片段会被忽略。
    """
    overrides: dict[str, int] = {}
    for item in raw_value.split(","):
        if "=" not in item:
            continue
        name, value = item.split("=", 1)
        name = name.strip()
        value = value.strip()
        if not name:
            continue
        try:
            overrides[name] = int(value)
        except ValueError:
            continue
    return overrides


def resolve_node_budget(node_name: str, settings: Settings | None = None) -> Budget:
    """解析指定 graph 节点的执行预算。

    Args:
        node_name: graph 节点名称。
        settings: 应用配置,未传入时读取全局配置。

    Returns:
        节点预算;覆写值为 0 时保留 0。
    """
    current_settings = settings or get_settings()
    overrides = parse_node_step_overrides(current_settings.graph_node_step_overrides)
    max_steps = overrides[node_name] if node_name in overrides else current_settings.graph_node_max_steps
    return Budget(max_steps=max_steps, token_budget=current_settings.react_token_budget, timeout_seconds=current_settings.react_timeout_seconds)


def _artifact_key_from_evidence(evidence: list[dict]) -> str | None:
    """从 evidence 中提取 artifact key。"""
    for item in evidence:
        value = item.get("artifact_key")
        if value:
            return str(value)
    return None


def _source_artifact_key_from_prompt(prompt: str) -> str:
    """从节点任务描述中提取输入 artifact key。"""
    return prompt.rsplit("输入 artifact:", 1)[-1].strip().rstrip("。")
