from collections.abc import Callable
from typing import Any

from langchain.agents import create_agent
from langchain.chat_models import init_chat_model

from app.core.config import Settings, get_settings
from app.graph.node_executor import Budget, ExecutorResult
from app.orchestrator.tool_registry import ToolSpec, build_langchain_tool


AgentFactory = Callable[..., Any]
ModelFactory = Callable[[Settings], Any]


class LangChainAgentExecutor:
    """基于 LangChain create_agent 的 graph 节点执行器。"""

    def __init__(
        self,
        settings: Settings | None = None,
        model_factory: ModelFactory | None = None,
        agent_factory: AgentFactory = create_agent,
    ) -> None:
        """初始化执行器。

        Args:
            settings: 应用配置,未传入时读取全局配置。
            model_factory: 可注入的模型工厂,测试中用于避免真实 LLM。
            agent_factory: 可注入的 agent 工厂,默认使用 LangChain create_agent。

        Returns:
            无返回值。
        """
        self.settings = settings or get_settings()
        self.model_factory = model_factory or _build_chat_model
        self.agent_factory = agent_factory

    def run(self, sop_prompt: str, tools: list[ToolSpec], budget: Budget, project_id: str) -> ExecutorResult:
        """执行单个 LangChain agent 节点。

        Args:
            sop_prompt: 节点 SOP Prompt。
            tools: 当前节点允许使用的工具规格列表。
            budget: 节点内执行预算。
            project_id: 当前案件工作区 ID,用于 trace 关联。

        Returns:
            不含长正文的节点执行结果;配置缺失、预算耗尽或模型失败时显式失败。
        """
        if budget.max_steps <= 0:
            return ExecutorResult(done=False, error="max_steps")
        if budget.token_budget <= 0:
            return ExecutorResult(done=False, error="token_budget")
        if budget.timeout_seconds <= 0:
            return ExecutorResult(done=False, error="timeout")
        if not self.settings.llm_base_url or not self.settings.llm_model or not self.settings.llm_api_key:
            return ExecutorResult(done=False, error="llm_config_missing")
        try:
            model = self.model_factory(self.settings)
            agent = self.agent_factory(model=model, tools=_to_langchain_tools(tools), system_prompt=sop_prompt)
            output = agent.invoke(
                {"messages": [{"role": "user", "content": "请按 SOP 完成当前节点任务,并在最终消息中仅返回产物 artifact key。"}]},
                {"recursion_limit": 2 * budget.max_steps + 1},
            )
        except Exception as exc:
            return ExecutorResult(done=False, error="model_call_failed", trace_events=[{"event": "langchain_agent_failed", "error": type(exc).__name__}])
        artifact_key = _artifact_key_from_agent_output(output)
        if not artifact_key:
            return ExecutorResult(done=False, error="empty_output")
        return ExecutorResult(done=True, artifact_key=artifact_key)


def _build_chat_model(settings: Settings) -> Any:
    """按 OpenAI 兼容配置初始化 LangChain chat model。

    Args:
        settings: 应用配置。

    Returns:
        LangChain chat model 实例。
    """
    return init_chat_model(
        settings.llm_model,
        model_provider="openai",
        base_url=settings.llm_base_url,
        api_key=settings.llm_api_key,
        temperature=settings.llm_temperature,
        max_tokens=settings.llm_max_tokens,
        timeout=settings.llm_timeout,
        max_retries=settings.llm_retry_count,
    )


def _to_langchain_tools(tools: list[ToolSpec]) -> list[Any]:
    """将已启用工具转换为 LangChain 工具列表。

    Args:
        tools: 当前节点工具规格列表。

    Returns:
        LangChain create_agent 可消费的工具列表。
    """
    return [build_langchain_tool(spec.name, spec.runner, spec.description, spec.input_schema) for spec in tools if spec.enabled]


def _artifact_key_from_agent_output(output: Any) -> str | None:
    """从 LangChain agent 输出中提取最终 artifact key。

    Args:
        output: agent.invoke 返回值。

    Returns:
        去除空白后的 artifact key;无法提取时返回 None。
    """
    if isinstance(output, dict):
        messages = output.get("messages")
        if isinstance(messages, list) and messages:
            content = getattr(messages[-1], "content", None)
            if content is None and isinstance(messages[-1], dict):
                content = messages[-1].get("content")
            if content is not None:
                value = str(content).strip()
                return value or None
        artifact_key = output.get("artifact_key")
        if artifact_key:
            return str(artifact_key).strip() or None
    if isinstance(output, str):
        value = output.strip()
        return value or None
    return None
