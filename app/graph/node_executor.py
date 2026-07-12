from dataclasses import dataclass, field
from typing import Protocol

from app.core.config import Settings, get_settings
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
