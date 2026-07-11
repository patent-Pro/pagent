from app.core.config import Settings
from app.graph.node_executor import BoundedReActExecutor, Budget, parse_node_step_overrides, resolve_node_budget
from app.orchestrator.react_loop import ToolObservation
from app.orchestrator.tool_registry import ToolSpec
from app.tools.draft_workspace import DraftWorkspaceTool
from app.tools.llm import LLMResponse
from app.tools.subagents import build_patent_drafting_subagent_specs


class RecordingLLM:
    """记录调用的 fake LLM。"""

    def __init__(self, content: str) -> None:
        """初始化 fake LLM。"""
        self.content = content
        self.calls: list[dict] = []

    def generate(self, **kwargs) -> LLMResponse:
        """记录调用参数并返回固定内容。"""
        self.calls.append(kwargs)
        return LLMResponse(content={"content": self.content})


class NeverRunTool:
    """用于验证预算耗尽时不会调用工具。"""

    def __init__(self) -> None:
        """初始化测试工具。"""
        self.calls = 0

    def run(self, tool_input: dict) -> ToolObservation:
        """记录工具调用。"""
        self.calls += 1
        return ToolObservation(tool_name="never_run", evidence=[{"ok": True}], sufficient=True)


def test_parse_node_step_overrides_ignores_invalid_items() -> None:
    """节点步数覆写应解析合法项并忽略无效片段。"""
    overrides = parse_node_step_overrides("patent_searcher=12, broken, description_writer_part2=16,zero=0")

    assert overrides == {"patent_searcher": 12, "description_writer_part2": 16, "zero": 0}


def test_resolve_node_budget_uses_override_without_swallowing_zero() -> None:
    """节点预算覆写为 0 时应保留 0,不回退默认值。"""
    settings = Settings(graph_node_max_steps=8, graph_node_step_overrides="claims_writer=0")

    budget = resolve_node_budget("claims_writer", settings)

    assert budget == Budget(max_steps=0, token_budget=settings.react_token_budget, timeout_seconds=settings.react_timeout_seconds)


def test_bounded_react_executor_returns_failure_when_budget_exhausted() -> None:
    """预算耗尽时执行器应返回失败结果,不抛裸异常。"""
    tool = NeverRunTool()
    executor = BoundedReActExecutor(settings=Settings())

    result = executor.run(
        sop_prompt="执行测试任务",
        tools=[ToolSpec(name="never_run", runner=tool, description="测试工具")],
        budget=Budget(max_steps=0, token_budget=100, timeout_seconds=10),
        project_id="temp_case_a",
    )

    assert result.done is False
    assert result.error == "max_steps"
    assert result.artifact_key is None
    assert tool.calls == 0


def test_subagent_specs_bind_project_workspace(tmp_path) -> None:
    """graph 执行路径应能让子代理绑定指定 project_id,避免默认工作区污染。"""
    settings = Settings(draft_workspace_dir=str(tmp_path))
    workspace_a = DraftWorkspaceTool(settings, project_id="temp_case_a")
    workspace_b = DraftWorkspaceTool(settings, project_id="temp_case_b")
    workspace_a.run({"action": "write", "artifact_key": "01_input/raw_document.md", "content": "案件 A"})
    workspace_b.run({"action": "write", "artifact_key": "01_input/raw_document.md", "content": "案件 B"})
    llm = RecordingLLM("案件 A 解析")
    tool = next(
        spec.runner
        for spec in build_patent_drafting_subagent_specs(settings, llm_client=llm, project_id="temp_case_a")
        if spec.name == "input_parser"
    )

    observation = tool.run({"source_artifact_key": "01_input/raw_document.md"})
    parsed_a = workspace_a.run({"action": "read", "artifact_key": "01_input/parsed_info.json"})
    parsed_b = workspace_b.run({"action": "read", "artifact_key": "01_input/parsed_info.json"})

    assert observation.error is None
    assert parsed_a.evidence[0]["content"] == "案件 A 解析"
    assert parsed_b.error == "artifact_not_found"
    assert "案件 A" in llm.calls[0]["prompt"]
