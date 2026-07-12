from dataclasses import dataclass
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import ConfigDict, create_model

from app.core.config import Settings, get_settings
from app.orchestrator.react_loop import ReActTool, ToolObservation
from app.orchestrator.react_policy import ToolCard
from app.tools.draft_workspace import DraftWorkspaceTool
from app.tools.file_extract import FileExtractTool
from app.tools.legal_status import LegalStatusTool
from app.tools.official_fee import OfficialFeeTool
from app.tools.patent_search import PatentSearchTool
from app.tools.retrieval import Retriever, RetrievalResult, build_retriever
from app.tools.skill_loader import ALLOWED_SKILL_DOCS, SkillLoaderTool
from app.tools.todo import TodoTool
from app.tools.websearch import WebSearchTool


QUERY_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "top_k": {"type": "integer"},
        "as_of": {"type": ["string", "null"]},
        "fetch_k": {"type": ["integer", "null"]},
        "step_index": {"type": "integer"},
    },
    "required": ["query"],
    "additionalProperties": True,
}

PATENT_SEARCH_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "query": {"type": "string"},
        "top_k": {"type": "integer"},
        "country": {"type": "string"},
        "status": {"type": "string"},
        "step_index": {"type": "integer"},
    },
    "required": ["query"],
    "additionalProperties": True,
}

FILE_EXTRACT_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "path": {"type": "string"},
        "url": {"type": "string"},
        "artifact_key": {"type": "string"},
    },
    "additionalProperties": False,
}

_DRAFTING_NODE_TOOL_WHITELIST: dict[str, list[str]] = {
    "input_parser": ["draft_workspace", "file_extract"],
    "patent_searcher": ["draft_workspace", "patent_search", "file_extract"],
    "outline_generator": ["draft_workspace", "skill_loader"],
    "claims_writer": ["draft_workspace", "skill_loader"],
    "description_writer_part1": ["draft_workspace", "skill_loader"],
    "description_writer_part2": ["draft_workspace", "skill_loader"],
    "diagram_generator": ["draft_workspace", "skill_loader"],
    "abstract_writer": ["draft_workspace", "skill_loader"],
    "markdown_merger": ["draft_workspace"],
}


@dataclass
class ToolSpec:
    """Agentic 工具注册元数据。

    Args:
        name: 工具名称。
        runner: 工具执行器。
        description: 工具用途描述,供 policy 决策使用。
        input_schema: 工具输入 JSON schema。
        external: 是否为外部工具。
        enabled: 当前配置下是否启用。
    """

    name: str
    runner: ReActTool
    description: str = ""
    input_schema: dict[str, Any] | None = None
    external: bool = False
    enabled: bool = True


class ToolRegistry:
    """Agentic 工具白名单注册表。"""

    def __init__(self, settings: Settings | None = None) -> None:
        """初始化工具注册表。

        Args:
            settings: 应用配置,未传入时读取全局配置。
        """
        self.settings = settings or get_settings()
        self._tools: dict[str, ToolSpec] = {}

    def register(self, spec: ToolSpec) -> None:
        """注册一个可被主循环调用的工具。

        Args:
            spec: 工具注册元数据。
        """
        self._tools[spec.name] = spec

    def get(self, name: str) -> ReActTool | None:
        """按工具名返回可用工具。

        Args:
            name: 工具名称。

        Returns:
            工具对象;未知或禁用时返回 None。
        """
        spec = self._tools.get(name)
        if spec is None or not spec.enabled:
            return None
        return spec.runner

    def available_tools(self) -> dict[str, ReActTool]:
        """返回当前启用工具映射。

        Returns:
            工具名到工具对象的映射。
        """
        return {name: spec.runner for name, spec in self._tools.items() if spec.enabled}

    def tool_cards(self, allowed_tools: list[str] | None = None) -> list[ToolCard]:
        """返回可供 policy 决策的工具卡片。

        Args:
            allowed_tools: 当前场景允许的工具名;未传入时返回全部启用工具。

        Returns:
            已启用且被允许的工具卡片列表。
        """
        allowed = set(allowed_tools) if allowed_tools is not None else None
        cards = []
        for name, spec in self._tools.items():
            if not spec.enabled or (allowed is not None and name not in allowed):
                continue
            cards.append(ToolCard(name=name, description=spec.description, input_schema=spec.input_schema or {}))
        return cards

    def tool_specs(self) -> dict[str, ToolSpec]:
        """返回工具元数据映射。"""
        return dict(self._tools)

    def run(self, name: str, tool_input: dict[str, Any]) -> ToolObservation:
        """执行已注册工具,未知或禁用时安全失败。

        Args:
            name: 工具名称。
            tool_input: 工具输入。

        Returns:
            工具 observation。
        """
        spec = self._tools.get(name)
        if spec is None:
            return ToolObservation(tool_name=name, error="tool_unavailable")
        if not spec.enabled:
            return ToolObservation(tool_name=name, error="tool_unavailable", external=spec.external)
        try:
            return spec.runner.run(tool_input)
        except Exception:
            return ToolObservation(tool_name=name, error="tool_unavailable", external=spec.external)


class KBRetrievalTool:
    """知识库检索 ReAct 工具。"""

    def __init__(self, retriever: Retriever, settings: Settings) -> None:
        """初始化 KB 检索工具。

        Args:
            retriever: 底层检索器。
            settings: 应用配置。
        """
        self.retriever = retriever
        self.settings = settings

    def run(self, tool_input: dict[str, Any]) -> ToolObservation:
        """执行 KB 检索。

        Args:
            tool_input: 包含 query、top_k、as_of、fetch_k 的结构化输入。

        Returns:
            归一化后的检索 observation。
        """
        query = str(tool_input.get("query") or "").strip()
        if not query:
            return ToolObservation(tool_name="kb_retrieval", error="invalid_input")
        top_k = int(tool_input.get("top_k") or self.settings.retrieval_top_k)
        as_of = tool_input.get("as_of")
        fetch_k = tool_input.get("fetch_k")
        try:
            results = self.retriever.search(query, top_k=top_k, as_of=as_of, fetch_k=fetch_k)
        except Exception:
            return ToolObservation(tool_name="kb_retrieval", error="tool_unavailable")
        evidence = [self._result_to_evidence(result) for result in results[:top_k]]
        top_score = max((self._result_score(result) for result in results), default=0.0)
        return ToolObservation(
            tool_name="kb_retrieval",
            evidence=evidence,
            sufficient=bool(evidence),
            top_score=top_score,
        )

    def _result_to_evidence(self, result: RetrievalResult) -> dict[str, Any]:
        """将检索结果转换为通用 evidence。"""
        provenance: dict[str, Any] = {
            "source": result.provenance.get("source", "local://unknown"),
            "document_id": result.provenance.get("document_id", "unknown"),
        }
        for key in ("locator", "doc_type"):
            if result.provenance.get(key):
                provenance[key] = result.provenance[key]
        for key in ("law_name", "version", "effective_date", "expiry_date", "status", "source_url", "retrieved_at"):
            value = getattr(result, key)
            if value:
                provenance[key] = value
        return {
            "content": result.content,
            "provenance": provenance,
            "score": result.score,
            "similarity": result.similarity,
        }

    def _result_score(self, result: RetrievalResult) -> float:
        """读取检索分数,优先 similarity。"""
        if result.similarity:
            return float(result.similarity)
        if result.score:
            return float(result.score)
        return 0.0


def build_default_tool_registry(settings: Settings | None = None, retriever: Retriever | None = None) -> ToolRegistry:
    """构建默认 agentic 工具注册表。

    Args:
        settings: 应用配置。
        retriever: 可注入 KB 检索器,测试中用于避免真实外部依赖。

    Returns:
        默认工具注册表。
    """
    current_settings = settings or get_settings()
    registry = ToolRegistry(settings=current_settings)
    registry.register(
        ToolSpec(
            name="kb_retrieval",
            runner=KBRetrievalTool(retriever or build_retriever(current_settings), current_settings),
            description="检索本地专利知识库、法规和既有材料,用于获取可引用 evidence。",
            input_schema=QUERY_INPUT_SCHEMA,
            external=False,
            enabled=True,
        )
    )
    registry.register(
        ToolSpec(
            name="draft_workspace",
            runner=DraftWorkspaceTool(current_settings),
            description="维护专利文书项目工作区 artifact,支持 read/write/list/merge,长正文只通过 workspace key 流转。",
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["write", "read", "list", "merge"]},
                    "artifact_key": {"type": "string"},
                    "content": {"type": "string"},
                    "prefix": {"type": "string"},
                    "source_artifact_keys": {"type": "array", "items": {"type": "string"}},
                    "output_artifact_key": {"type": "string"},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
            external=False,
            enabled=True,
        )
    )
    registry.register(
        ToolSpec(
            name="skill_loader",
            runner=SkillLoaderTool(current_settings),
            description="按白名单读取本地 Markdown 专利技能文档,不允许任意路径或 Python 源码。",
            input_schema={
                "type": "object",
                "properties": {"skill_name": {"type": "string", "enum": list(ALLOWED_SKILL_DOCS)}},
                "required": ["skill_name"],
                "additionalProperties": False,
            },
            external=False,
            enabled=True,
        )
    )
    registry.register(
        ToolSpec(
            name="patent_search",
            runner=PatentSearchTool(current_settings),
            description="受联网配置和 SerpAPI Key 门控的专利检索工具,支持 query/top_k/country/status 并默认安全降级。",
            input_schema=PATENT_SEARCH_INPUT_SCHEMA,
            external=True,
            enabled=True,
        )
    )
    registry.register(
        ToolSpec(
            name="todo",
            runner=TodoTool(),
            description="维护 Leader 或子代理的完整 todo 列表,支持 owner 隔离与上下文渲染。",
            input_schema={
                "type": "object",
                "properties": {
                    "owner": {"type": "string"},
                    "action": {"type": "string", "enum": ["replace", "render"]},
                    "todos": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "content": {"type": "string"},
                                "status": {"type": "string", "enum": ["pending", "in_progress", "done"]},
                            },
                            "required": ["content", "status"],
                            "additionalProperties": False,
                        },
                    },
                },
                "required": ["owner"],
                "additionalProperties": False,
            },
            external=False,
            enabled=True,
        )
    )
    from app.tools.subagents import build_patent_drafting_subagent_specs

    for subagent_spec in build_patent_drafting_subagent_specs(current_settings):
        registry.register(subagent_spec)
    external_enabled = getattr(current_settings, "agentic_external_tools_enabled", False)
    registry.register(
        ToolSpec(
            name="websearch",
            runner=WebSearchTool(),
            description="查询公开网络信息或最新资料,返回带来源和 retrieved_at 的外部 evidence。",
            input_schema=QUERY_INPUT_SCHEMA,
            external=True,
            enabled=external_enabled and getattr(current_settings, "websearch_enabled", False),
        )
    )
    registry.register(
        ToolSpec(
            name="legal_status",
            runner=LegalStatusTool(),
            description="查询专利法律状态,返回需官方核对的状态 evidence。",
            input_schema=QUERY_INPUT_SCHEMA,
            external=True,
            enabled=external_enabled and getattr(current_settings, "legal_status_enabled", False),
        )
    )
    registry.register(
        ToolSpec(
            name="official_fee",
            runner=OfficialFeeTool(),
            description="查询专利官费或费用规则,返回带适用范围和核对提示的 evidence。",
            input_schema=QUERY_INPUT_SCHEMA,
            external=True,
            enabled=external_enabled and getattr(current_settings, "official_fee_enabled", False),
        )
    )
    return registry


def build_langchain_tool(name: str, runner: ReActTool, description: str, input_schema: dict[str, Any] | None = None) -> StructuredTool:
    """把现有 ReAct runner 包装为 LangChain 工具。

    Args:
        name: 工具名称。
        runner: 现有工具 runner。
        description: 工具描述。
        input_schema: 工具输入 JSON schema。

    Returns:
        可被 LangChain create_agent 调用的结构化工具。
    """

    def _run(**kwargs: Any) -> dict[str, Any]:
        observation = runner.run({key: value for key, value in kwargs.items() if value is not None})
        return {
            "ok": observation.error is None,
            "tool_name": observation.tool_name,
            "evidence": observation.evidence,
            "sufficient": observation.sufficient,
            "error": observation.error,
            "external": observation.external,
            "top_score": observation.top_score,
        }

    args_schema = _pydantic_model_from_json_schema(f"{name.title().replace('_', '')}Input", input_schema or {})
    return StructuredTool.from_function(func=_run, name=name, description=description, args_schema=args_schema)


def build_drafting_langchain_tool_specs(node_name: str, settings: Settings | None = None, project_id: str | None = None) -> list[ToolSpec]:
    """按 drafting 节点白名单构建 LangChain 工具元数据。

    Args:
        node_name: drafting graph 节点名称。
        settings: 应用配置。
        project_id: 当前案件工作区 ID。

    Returns:
        当前节点可用的工具元数据列表。
    """
    current_settings = settings or get_settings()
    requested = _DRAFTING_NODE_TOOL_WHITELIST.get(node_name, ["draft_workspace"])
    candidates: dict[str, ToolSpec] = {
        "draft_workspace": ToolSpec(
            name="draft_workspace",
            runner=DraftWorkspaceTool(current_settings, project_id=project_id),
            description="读取、写入、枚举和合并当前案件 workspace artifact。",
            input_schema={
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["write", "read", "list", "merge"]},
                    "artifact_key": {"type": "string"},
                    "content": {"type": "string"},
                    "prefix": {"type": "string"},
                    "source_artifact_keys": {"type": "array", "items": {"type": "string"}},
                    "output_artifact_key": {"type": "string"},
                },
                "required": ["action"],
                "additionalProperties": False,
            },
        ),
        "skill_loader": ToolSpec(
            name="skill_loader",
            runner=SkillLoaderTool(current_settings),
            description="按白名单读取本地 Markdown 专利技能文档。",
            input_schema={
                "type": "object",
                "properties": {"skill_name": {"type": "string", "enum": list(ALLOWED_SKILL_DOCS)}},
                "required": ["skill_name"],
                "additionalProperties": False,
            },
        ),
        "file_extract": ToolSpec(
            name="file_extract",
            runner=FileExtractTool(current_settings, project_id=project_id),
            description="抽取本地附件正文,用于把外部文件转换为可写入 workspace 的文本。",
            input_schema=FILE_EXTRACT_INPUT_SCHEMA,
        ),
    }
    if current_settings.allow_network and current_settings.serpapi_api_key:
        candidates["patent_search"] = ToolSpec(
            name="patent_search",
            runner=PatentSearchTool(current_settings),
            description="通过 SerpAPI 检索专利并返回规范化 evidence。",
            input_schema=PATENT_SEARCH_INPUT_SCHEMA,
            external=True,
        )
    return [candidates[name] for name in requested if name in candidates and candidates[name].enabled]


def build_drafting_langchain_tools(node_name: str, settings: Settings | None = None, project_id: str | None = None) -> list[StructuredTool]:
    """按 drafting 节点白名单构建 LangChain tools。

    Args:
        node_name: drafting graph 节点名称。
        settings: 应用配置。
        project_id: 当前案件工作区 ID。

    Returns:
        LangChain create_agent 可消费的工具列表。
    """
    specs = build_drafting_langchain_tool_specs(node_name, settings=settings, project_id=project_id)
    return [build_langchain_tool(spec.name, spec.runner, spec.description, spec.input_schema) for spec in specs]


def _pydantic_model_from_json_schema(model_name: str, schema: dict[str, Any]) -> type:
    """按简单 JSON schema 生成 LangChain tool 参数模型。

    Args:
        model_name: 参数模型名称。
        schema: 工具输入 JSON schema。

    Returns:
        允许 schema 字段和额外字段的 Pydantic 模型。
    """
    properties = schema.get("properties") if isinstance(schema, dict) else {}
    if not properties:
        properties = {
            "action": {},
            "artifact_key": {},
            "content": {},
            "prefix": {},
            "source_artifact_keys": {},
            "output_artifact_key": {},
            "skill_name": {},
            "query": {},
            "top_k": {},
            "country": {},
            "status": {},
            "path": {},
            "url": {},
        }
    fields = {name: (Any, None) for name in properties}
    return create_model(model_name, __config__=ConfigDict(extra="allow"), **fields)
