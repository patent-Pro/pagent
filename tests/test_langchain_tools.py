from app.core.config import Settings
from app.prompts.subagents.input_parser_prompt import INPUT_PARSER_PROMPT
from app.prompts.subagents.patent_searcher_prompt import PATENT_SEARCHER_PROMPT
from app.orchestrator.react_loop import ToolObservation
from app.orchestrator.tool_registry import (
    build_drafting_langchain_tools,
    build_drafting_langchain_tool_specs,
    build_langchain_tool,
)
from app.tools.patent_search import PatentSearchTool


class RecordingTool:
    """记录输入并返回固定 observation 的测试工具。"""

    def __init__(self) -> None:
        """初始化测试工具。"""
        self.calls: list[dict] = []

    def run(self, tool_input: dict) -> ToolObservation:
        """记录输入并返回 evidence。"""
        self.calls.append(tool_input)
        return ToolObservation(tool_name="recording", evidence=[{"artifact_key": "x.md", "content": "正文"}], sufficient=True)


class RecordingProvider:
    """记录 SerpAPI 参数的 fake provider。"""

    def __init__(self) -> None:
        """初始化 fake provider。"""
        self.calls: list[dict] = []

    def search(self, **kwargs) -> dict:
        """返回包含 PDF 字段的 fake 专利结果。"""
        self.calls.append(kwargs)
        return {
            "patents_results": [
                {
                    "title": "夹爪专利",
                    "publication_number": "CN123",
                    "abstract": "摘要",
                    "link": "https://patents.example/CN123",
                    "pdf": "https://patents.example/CN123.pdf",
                }
            ]
        }


def test_build_langchain_tool_invokes_existing_runner() -> None:
    """LangChain wrapper 应复用现有 runner,不复制业务逻辑。"""
    runner = RecordingTool()
    tool = build_langchain_tool("draft_workspace", runner, "工作区工具")

    result = tool.invoke({"action": "read", "artifact_key": "x.md"})

    assert runner.calls == [{"action": "read", "artifact_key": "x.md"}]
    assert result["ok"] is True
    assert result["tool_name"] == "recording"
    assert result["evidence"][0]["artifact_key"] == "x.md"


def test_drafting_langchain_tool_specs_filter_by_node_whitelist() -> None:
    """节点级工具白名单应只注入当前节点必要工具。"""
    specs = build_drafting_langchain_tool_specs("outline_generator", Settings(allow_network=False, serpapi_api_key=None), project_id="case-a")
    names = [spec.name for spec in specs]

    assert names == ["draft_workspace", "skill_loader"]
    assert all(spec.enabled for spec in specs)


def test_patent_search_is_excluded_when_network_or_key_missing() -> None:
    """联网关闭或 key 缺失时 patent_search 不应进入 LangChain 工具集。"""
    offline = build_drafting_langchain_tool_specs("patent_searcher", Settings(allow_network=False, serpapi_api_key="key"), project_id="case-a")
    no_key = build_drafting_langchain_tool_specs("patent_searcher", Settings(allow_network=True, serpapi_api_key=None), project_id="case-a")

    assert "patent_search" not in [spec.name for spec in offline]
    assert "patent_search" not in [spec.name for spec in no_key]


def test_patent_search_preserves_pdf_field() -> None:
    """patent_search 规范化结果应保留 PDF 链接字段。"""
    provider = RecordingProvider()
    tool = PatentSearchTool(Settings(allow_network=True, serpapi_api_key="key"), provider=provider)

    observation = tool.run({"query": "夹爪", "top_k": 1})

    assert observation.error is None
    assert observation.evidence[0]["pdf"] == "https://patents.example/CN123.pdf"


def test_drafting_prompts_reference_registered_tool_names_only() -> None:
    """drafting prompt 中不应残留已下线工具名。"""
    prompt_text = "\n".join([INPUT_PARSER_PROMPT, PATENT_SEARCHER_PROMPT])

    assert "office_to_md" not in prompt_text
    assert "MCP" not in prompt_text
    assert "file_extract" in prompt_text
    assert "patent_search" in prompt_text


def test_build_drafting_langchain_tools_returns_invokable_tools() -> None:
    """LangChain tools 应可被 fake agent 直接 invoke。"""
    tools = build_drafting_langchain_tools("outline_generator", Settings(allow_network=False), project_id="case-tools")
    by_name = {tool.name: tool for tool in tools}

    written = by_name["draft_workspace"].invoke({"action": "write", "artifact_key": "03_outline/patent_outline.md", "content": "大纲"})
    loaded = by_name["draft_workspace"].invoke({"action": "read", "artifact_key": "03_outline/patent_outline.md"})

    assert written["ok"] is True
    assert loaded["evidence"][0]["content"] == "大纲"
    assert "skill_loader" in by_name
