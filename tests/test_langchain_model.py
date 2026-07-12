from app.core.config import Settings
from app.graph.langchain_executor import LangChainAgentExecutor
from app.graph.node_executor import Budget
from app.orchestrator.react_loop import ToolObservation
from app.orchestrator.tool_registry import ToolSpec


class ScriptedAgent:
    """记录调用参数并返回脚本化消息的 fake agent。"""

    def __init__(self, content: str | None = "05_final/complete_patent.md", error: Exception | None = None) -> None:
        """初始化 fake agent。"""
        self.content = content
        self.error = error
        self.calls: list[dict] = []

    def invoke(self, payload: dict, config: dict) -> dict:
        """记录调用并返回 LangChain agent 形态的消息结果。"""
        self.calls.append({"payload": payload, "config": config})
        if self.error is not None:
            raise self.error
        return {"messages": [FakeMessage(self.content or "")]}


class FakeMessage:
    """提供 content 字段的 fake message。"""

    def __init__(self, content: str) -> None:
        """初始化 fake message。"""
        self.content = content


class FakeRunner:
    """测试用 LangChain 工具底层 runner。"""

    def run(self, tool_input: dict) -> ToolObservation:
        """返回稳定 observation。"""
        return ToolObservation(tool_name="draft_workspace", evidence=[tool_input], sufficient=True)


class RecordingFactory:
    """记录 create_agent 调用参数的 fake factory。"""

    def __init__(self, agent: ScriptedAgent) -> None:
        """初始化 fake factory。"""
        self.agent = agent
        self.calls: list[dict] = []

    def __call__(self, **kwargs) -> ScriptedAgent:
        """记录 create_agent 参数并返回 fake agent。"""
        self.calls.append(kwargs)
        return self.agent


def test_langchain_executor_returns_artifact_key_and_recursion_limit() -> None:
    """LangChain 执行器应返回 artifact key 并按步数换算 recursion_limit。"""
    agent = ScriptedAgent("04_content/claims.md")
    factory = RecordingFactory(agent)
    executor = LangChainAgentExecutor(
        settings=Settings(llm_base_url="https://llm.example/v1", llm_model="test-model", llm_api_key="test-key"),
        model_factory=lambda settings: "fake-model",
        agent_factory=factory,
    )

    result = executor.run(
        sop_prompt="撰写权利要求",
        tools=[ToolSpec(name="draft_workspace", runner=FakeRunner(), description="工作区")],
        budget=Budget(max_steps=3, token_budget=100, timeout_seconds=10),
        project_id="case-a",
    )

    assert result.done is True
    assert result.artifact_key == "04_content/claims.md"
    assert result.error is None
    assert factory.calls[0]["model"] == "fake-model"
    assert [tool.name for tool in factory.calls[0]["tools"]] == ["draft_workspace"]
    assert factory.calls[0]["system_prompt"] == "撰写权利要求"
    assert agent.calls[0]["payload"] == {"messages": [{"role": "user", "content": "请按 SOP 完成当前节点任务,并在最终消息中仅返回产物 artifact key。"}]}
    assert agent.calls[0]["config"] == {"recursion_limit": 7}


def test_langchain_executor_fails_when_llm_config_missing() -> None:
    """缺少 LLM 配置时应显式失败,不能调用模型或生成 fallback artifact。"""
    agent = ScriptedAgent("04_content/claims.md")
    executor = LangChainAgentExecutor(settings=Settings(), model_factory=lambda settings: "fake-model", agent_factory=RecordingFactory(agent))

    result = executor.run("任务", [], Budget(max_steps=1, token_budget=100, timeout_seconds=10), "case-a")

    assert result.done is False
    assert result.artifact_key is None
    assert result.error == "llm_config_missing"
    assert agent.calls == []


def test_langchain_executor_fails_on_empty_output() -> None:
    """模型空输出时应返回稳定失败结果。"""
    agent = ScriptedAgent("")
    executor = LangChainAgentExecutor(
        settings=Settings(llm_base_url="https://llm.example/v1", llm_model="test-model", llm_api_key="test-key"),
        model_factory=lambda settings: "fake-model",
        agent_factory=RecordingFactory(agent),
    )

    result = executor.run("任务", [], Budget(max_steps=1, token_budget=100, timeout_seconds=10), "case-a")

    assert result.done is False
    assert result.artifact_key is None
    assert result.error == "empty_output"


def test_langchain_executor_fails_on_model_error() -> None:
    """模型调用异常时应显式失败并记录错误事件。"""
    agent = ScriptedAgent(error=RuntimeError("boom"))
    executor = LangChainAgentExecutor(
        settings=Settings(llm_base_url="https://llm.example/v1", llm_model="test-model", llm_api_key="test-key"),
        model_factory=lambda settings: "fake-model",
        agent_factory=RecordingFactory(agent),
    )

    result = executor.run("任务", [], Budget(max_steps=1, token_budget=100, timeout_seconds=10), "case-a")

    assert result.done is False
    assert result.artifact_key is None
    assert result.error == "model_call_failed"
    assert result.trace_events == [{"event": "langchain_agent_failed", "error": "RuntimeError"}]


def test_langchain_executor_fails_on_budget_boundary() -> None:
    """步数预算耗尽时应失败且不调用 agent。"""
    agent = ScriptedAgent("04_content/claims.md")
    executor = LangChainAgentExecutor(
        settings=Settings(llm_base_url="https://llm.example/v1", llm_model="test-model", llm_api_key="test-key"),
        model_factory=lambda settings: "fake-model",
        agent_factory=RecordingFactory(agent),
    )

    result = executor.run("任务", [], Budget(max_steps=0, token_budget=100, timeout_seconds=10), "case-a")

    assert result.done is False
    assert result.error == "max_steps"
    assert agent.calls == []
