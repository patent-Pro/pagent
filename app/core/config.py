import logging
import os
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, Field


class Settings(BaseModel):
    """应用运行配置。

    Args:
        service_name: 服务名称,用于日志和观测字段。
        environment: 运行环境名称。
        log_level: 日志级别。
        log_format: 日志渲染格式,支持 auto、pretty、json。
        log_include_context: 是否向日志自动注入请求和节点上下文。
        log_max_field_length: 日志消息和结构化字段最大保留长度。
        log_sample_llm_call: 是否采样 LLM 调用日志;本轮仅公开配置。
        cot_capture_enabled: 是否采集推理正文到独立 reasoning sink。
        cot_capture_sources: 允许采集正文的推理信号来源。
        cot_max_chars: 单条推理正文最大保留字符数。
        cot_sink_path: 独立 reasoning sink 文件路径。
        cot_require_local_env: 是否仅允许 local 环境采集推理正文。
        llm_reasoning_enabled: 是否在 LLM 请求中启用 provider 原生思考参数。
        llm_reasoning_effort: 可选原生思考强度,如 low、medium、high。
        input_max_chars: Agent 短指令最大字符数。
        attachment_max_bytes: 单个附件最大字节数。
        attachment_max_count: 单次请求最大附件数量。
        attachment_max_chars: 单个附件抽取文本最大字符数。
        attachment_allowed_types: 附件扩展名白名单。
        attachment_storage_dir: 本地附件存储目录。
        allow_network: 运行时是否允许联网能力。
        draft_workspace_dir: 专利文书生成 artifact 工作目录,空字符串表示内存工作区。
        draft_artifact_max_chars: 单个专利文书 artifact 最大字符数。
        subagent_timeout_seconds: 子代理工具默认超时时间。
        skill_dir: Markdown 技能文档目录。
        patent_search_top_k: 专利检索默认返回条数。
        serpapi_api_key: SerpAPI Key,用于真实专利检索。
        graph_enabled: drafting 链路是否启用 LangGraph 编排。
        graph_checkpoint_dir: graph checkpoint 目录,空字符串表示内存模式。
        graph_parallel: 是否启用 graph 并行分支。
        graph_stage_max_retries: graph 阶段 artifact 审查重试上限。
        graph_interrupt_after_outline: 是否预留大纲后中断点。
        graph_node_max_steps: graph 节点内 ReAct 默认步数预算。
        graph_node_step_overrides: graph 节点步数预算覆写配置。
        llm_base_url: OpenAI 兼容 LLM 端点地址,默认不配置。
        llm_model: 默认 LLM 模型名称。
        llm_api_key: 可选 LLM API Key,默认不配置。
        llm_temperature: 默认采样温度。
        llm_max_tokens: 默认最大输出 token 数。
        llm_timeout: 默认请求超时时间。
        llm_retry_count: 默认重试次数。
        llm_retry_backoff: 默认重试退避秒数。
        llm_cheap_model: 可选便宜模型档位。
        llm_strong_model: 可选强模型档位。
        allow_cloud_sensitive_content: 是否允许向云模型发送完整敏感内容。
        redaction_enabled: 是否启用默认脱敏。
        external_translation_agent_url: 可选外部翻译 agent 地址,默认不配置。
        memory_enabled: 是否启用会话记忆。
        memory_db_path: 会话记忆 SQLite 数据库路径。
        memory_history_window: 会话记忆保留的最近原文 turn 数。
        memory_token_budget: 触发摘要的字符预算。
        memory_summary_model: 可选摘要模型名称。
        retrieval_backend: 检索后端名称。
        retrieval_top_k: 默认检索召回数量。
        retrieval_max_steps: 检索最大步数。
        retrieval_token_budget: 检索 evidence token 预算。
        retrieval_timeout_seconds: 检索超时时间。
        react_policy_driver: ReAct policy 驱动类型。
        react_max_steps: ReAct 最大步数。
        react_policy_model: ReAct 决策模型。
        react_policy_temperature: ReAct 决策温度。
        react_use_llm_judge: 是否使用 LLM 判断充分性。
        react_sufficient_score_threshold: ReAct 阈值兜底的充分性分数门槛。
        react_observation_digest_chars: ReAct observation 摘要字符上限。
        react_reflect_model: ReAct 反思模型。
        react_token_budget: ReAct evidence token 预算。
        react_timeout_seconds: ReAct 主循环超时时间。
        agentic_enabled: 是否启用 R7 agentic 主循环。
        agentic_external_tools_enabled: 是否允许外部工具进入白名单。
        agentic_default_tools: 默认 agentic 工具列表。
        websearch_enabled: 是否启用 websearch 工具。
        legal_status_enabled: 是否启用法律状态查询工具。
        official_fee_enabled: 是否启用官费查询工具。
        retrieval_default_status: 默认法规版本状态。
        retrieval_enable_time_filter: 是否启用法规时间过滤。
        retrieval_fetch_k: 重排、融合和改写前候选数。
        retrieval_use_rerank: 是否启用重排。
        rerank_base_url: OpenAI 兼容 rerank 端点。
        rerank_model: reranker 模型名。
        rerank_api_key: 可选 reranker API Key。
        rerank_top_k: 重排后保留数,未配置时回退调用方 top_k。
        retrieval_use_hybrid: 是否启用 dense + sparse 混合检索。
        sparse_encoder: 稀疏编码器类型。
        sparse_base_url: 外部稀疏编码服务地址。
        sparse_model: 外部稀疏编码模型名。
        hybrid_fusion: 混合检索融合方式。
        retrieval_use_query_rewrite: 是否启用查询改写。
        query_rewrite_backend: 查询改写后端,llm 走 chat completions,service 走旧 HTTP 服务。
        query_rewrite_mode: 查询改写模式。
        query_rewrite_count: 改写式或假设文档数量。
        query_rewrite_model: 查询改写模型,为空时回退便宜模型或默认模型。
        query_rewrite_temperature: 查询改写采样温度。
        law_stale_days: 法规检索时间超过该天数后提示核对。
        qdrant_url: Qdrant 服务地址。
        qdrant_api_key: 可选 Qdrant API Key。
        qdrant_collection: Qdrant 集合名称。
        embedding_base_url: OpenAI 兼容 embedding 端点地址。
        embedding_vector_size: embedding 向量维度。
        embedding_model: embedding 模型名称。
        embedding_api_key: 可选 embedding API Key。

    Returns:
        应用配置对象。
    """

    service_name: str = "patent-agent"
    environment: str = "local"
    log_level: str = "INFO"
    log_format: str = "auto"
    log_include_context: bool = True
    log_max_field_length: int = 205
    log_sample_llm_call: bool = False
    cot_capture_enabled: bool = False
    cot_capture_sources: list[str] = Field(default_factory=lambda: ["native_cot", "thought", "reason"])
    cot_max_chars: int = 1200
    cot_sink_path: str = "logs/reasoning.jsonl"
    cot_require_local_env: bool = True
    llm_reasoning_enabled: bool = False
    llm_reasoning_effort: str | None = None
    input_max_chars: int = 2000
    attachment_max_bytes: int = 10485760
    attachment_max_count: int = 5
    attachment_max_chars: int = 50000
    attachment_allowed_types: list[str] = Field(default_factory=lambda: [".txt", ".md", ".docx", ".pptx"])
    attachment_storage_dir: str = ".pagent_attachments"
    allow_network: bool = True
    draft_workspace_dir: str = ""
    draft_artifact_max_chars: int = 80000
    subagent_timeout_seconds: int = 30
    skill_dir: str = "app/skills_docs"
    patent_search_top_k: int = 10
    serpapi_api_key: str | None = Field(default=None, exclude=True)
    graph_enabled: bool = True
    graph_checkpoint_dir: str = ""
    graph_parallel: bool = True
    graph_stage_max_retries: int = 2
    graph_interrupt_after_outline: bool = False
    graph_node_max_steps: int = 8
    graph_node_step_overrides: str = ""
    llm_base_url: str | None = None
    llm_model: str = ""
    llm_api_key: str | None = Field(default=None, exclude=True)
    llm_temperature: float = 0.2
    llm_max_tokens: int = 2048
    llm_timeout: float = 30.0
    llm_retry_count: int = 2
    llm_retry_backoff: float = 0.5
    llm_cheap_model: str | None = None
    llm_strong_model: str | None = None
    allow_cloud_sensitive_content: bool = False
    redaction_enabled: bool = True
    external_translation_agent_url: str | None = None
    memory_enabled: bool = True
    memory_db_path: str = "./pagent_memory.db"
    memory_history_window: int = 6
    memory_token_budget: int = 1500
    memory_summary_model: str | None = None
    retrieval_backend: str = "qdrant"
    retrieval_top_k: int = 3
    retrieval_max_steps: int = 1
    retrieval_token_budget: int = 1000
    retrieval_timeout_seconds: int = 10
    react_policy_driver: str = "llm"
    react_max_steps: int = 4
    react_policy_model: str | None = None
    react_policy_temperature: float = 0.0
    react_use_llm_judge: bool = True
    react_sufficient_score_threshold: float = 0.5
    react_observation_digest_chars: int = 600
    react_reflect_model: str | None = None
    react_token_budget: int = 1000
    react_timeout_seconds: int = 10
    agentic_enabled: bool = True
    agentic_external_tools_enabled: bool = False
    agentic_default_tools: str = "kb_retrieval"
    websearch_enabled: bool = False
    legal_status_enabled: bool = False
    official_fee_enabled: bool = False
    retrieval_default_status: str = "current"
    retrieval_enable_time_filter: bool = True
    retrieval_fetch_k: int = 30
    retrieval_use_rerank: bool = False
    rerank_base_url: str | None = None
    rerank_model: str = ""
    rerank_api_key: str | None = Field(default=None, exclude=True)
    rerank_top_k: int | None = None
    retrieval_use_hybrid: bool = False
    sparse_encoder: str = "local"
    sparse_base_url: str | None = None
    sparse_model: str = ""
    hybrid_fusion: str = "rrf"
    retrieval_use_query_rewrite: bool = False
    query_rewrite_backend: str = "llm"
    query_rewrite_mode: str = "multi"
    query_rewrite_count: int = 3
    query_rewrite_model: str | None = None
    query_rewrite_temperature: float = 0.3
    law_stale_days: int = 365
    qdrant_url: str | None = None
    qdrant_api_key: str | None = Field(default=None, exclude=True)
    qdrant_collection: str = "patent_kb"
    embedding_base_url: str | None = None
    embedding_vector_size: int = 1024
    embedding_model: str = ""
    embedding_api_key: str | None = Field(default=None, exclude=True)

    def to_public_dict(self) -> dict[str, str | None]:
        """返回不包含敏感字段的公开配置。

        Returns:
            可安全记录或展示的配置字典。
        """
        return {
            "service_name": self.service_name,
            "environment": self.environment,
            "log_level": self.log_level,
            "log_format": self.log_format,
            "log_include_context": str(self.log_include_context),
            "log_max_field_length": str(self.log_max_field_length),
            "log_sample_llm_call": str(self.log_sample_llm_call),
            "cot_capture_enabled": str(self.cot_capture_enabled),
            "cot_capture_sources": ",".join(self.cot_capture_sources),
            "cot_max_chars": str(self.cot_max_chars),
            "cot_sink_path": self.cot_sink_path,
            "cot_require_local_env": str(self.cot_require_local_env),
            "llm_reasoning_enabled": str(self.llm_reasoning_enabled),
            "llm_reasoning_effort": self.llm_reasoning_effort,
            "input_max_chars": str(self.input_max_chars),
            "attachment_max_bytes": str(self.attachment_max_bytes),
            "attachment_max_count": str(self.attachment_max_count),
            "attachment_max_chars": str(self.attachment_max_chars),
            "attachment_allowed_types": ",".join(self.attachment_allowed_types),
            "attachment_storage_dir": self.attachment_storage_dir,
            "allow_network": str(self.allow_network),
            "draft_workspace_dir": self.draft_workspace_dir,
            "draft_artifact_max_chars": str(self.draft_artifact_max_chars),
            "subagent_timeout_seconds": str(self.subagent_timeout_seconds),
            "skill_dir": self.skill_dir,
            "patent_search_top_k": str(self.patent_search_top_k),
            "graph_enabled": str(self.graph_enabled),
            "graph_checkpoint_dir": self.graph_checkpoint_dir,
            "graph_parallel": str(self.graph_parallel),
            "graph_stage_max_retries": str(self.graph_stage_max_retries),
            "graph_interrupt_after_outline": str(self.graph_interrupt_after_outline),
            "graph_node_max_steps": str(self.graph_node_max_steps),
            "graph_node_step_overrides": self.graph_node_step_overrides,
            "llm_base_url": self.llm_base_url,
            "llm_model": self.llm_model,
            "llm_temperature": str(self.llm_temperature),
            "llm_max_tokens": str(self.llm_max_tokens),
            "llm_timeout": str(self.llm_timeout),
            "llm_retry_count": str(self.llm_retry_count),
            "llm_retry_backoff": str(self.llm_retry_backoff),
            "llm_cheap_model": self.llm_cheap_model,
            "llm_strong_model": self.llm_strong_model,
            "allow_cloud_sensitive_content": str(self.allow_cloud_sensitive_content),
            "redaction_enabled": str(self.redaction_enabled),
            "external_translation_agent_url": self.external_translation_agent_url,
            "memory_enabled": str(self.memory_enabled),
            "memory_db_path": self.memory_db_path,
            "memory_history_window": str(self.memory_history_window),
            "memory_token_budget": str(self.memory_token_budget),
            "memory_summary_model": self.memory_summary_model,
            "retrieval_backend": self.retrieval_backend,
            "retrieval_top_k": str(self.retrieval_top_k),
            "retrieval_max_steps": str(self.retrieval_max_steps),
            "retrieval_token_budget": str(self.retrieval_token_budget),
            "retrieval_timeout_seconds": str(self.retrieval_timeout_seconds),
            "react_policy_driver": self.react_policy_driver,
            "react_max_steps": str(self.react_max_steps),
            "react_policy_model": self.react_policy_model,
            "react_policy_temperature": str(self.react_policy_temperature),
            "react_use_llm_judge": str(self.react_use_llm_judge),
            "react_sufficient_score_threshold": str(self.react_sufficient_score_threshold),
            "react_observation_digest_chars": str(self.react_observation_digest_chars),
            "react_reflect_model": self.react_reflect_model,
            "react_token_budget": str(self.react_token_budget),
            "react_timeout_seconds": str(self.react_timeout_seconds),
            "agentic_enabled": str(self.agentic_enabled),
            "agentic_external_tools_enabled": str(self.agentic_external_tools_enabled),
            "agentic_default_tools": self.agentic_default_tools,
            "websearch_enabled": str(self.websearch_enabled),
            "legal_status_enabled": str(self.legal_status_enabled),
            "official_fee_enabled": str(self.official_fee_enabled),
            "retrieval_default_status": self.retrieval_default_status,
            "retrieval_enable_time_filter": str(self.retrieval_enable_time_filter),
            "retrieval_fetch_k": str(self.retrieval_fetch_k),
            "retrieval_use_rerank": str(self.retrieval_use_rerank),
            "rerank_base_url": self.rerank_base_url,
            "rerank_model": self.rerank_model,
            "rerank_top_k": None if self.rerank_top_k is None else str(self.rerank_top_k),
            "retrieval_use_hybrid": str(self.retrieval_use_hybrid),
            "sparse_encoder": self.sparse_encoder,
            "sparse_base_url": self.sparse_base_url,
            "sparse_model": self.sparse_model,
            "hybrid_fusion": self.hybrid_fusion,
            "retrieval_use_query_rewrite": str(self.retrieval_use_query_rewrite),
            "query_rewrite_backend": self.query_rewrite_backend,
            "query_rewrite_mode": self.query_rewrite_mode,
            "query_rewrite_count": str(self.query_rewrite_count),
            "query_rewrite_model": self.query_rewrite_model,
            "query_rewrite_temperature": str(self.query_rewrite_temperature),
            "law_stale_days": str(self.law_stale_days),
            "qdrant_url": self.qdrant_url,
            "qdrant_collection": self.qdrant_collection,
            "embedding_base_url": self.embedding_base_url,
            "embedding_vector_size": str(self.embedding_vector_size),
            "embedding_model": self.embedding_model,
        }


def _load_local_dotenv() -> None:
    """读取项目根目录 .env 到当前进程环境变量。

    Returns:
        无返回值;已有环境变量不会被 .env 覆盖。
    """
    if os.getenv("PYTEST_CURRENT_TEST"):
        return
    dotenv_paths = [Path.cwd() / ".env", Path(__file__).resolve().parents[2] / ".env"]
    dotenv_path = next((path for path in dotenv_paths if path.exists()), None)
    if dotenv_path is None:
        return
    for line in dotenv_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        key, value = stripped.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _get_bool_env(name: str, default: bool) -> bool:
    """读取布尔环境变量。

    Args:
        name: 环境变量名称。
        default: 未配置时使用的默认值。

    Returns:
        解析后的布尔值。
    """
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def _get_optional_int_env(name: str) -> int | None:
    """读取可选整数环境变量。"""
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return None
    return int(value)


def _get_list_env(name: str, default: list[str]) -> list[str]:
    """读取逗号分隔的字符串列表环境变量。"""
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return list(default)
    return [item.strip() for item in value.split(",") if item.strip()]


@lru_cache
def get_settings() -> Settings:
    """获取应用配置单例。

    Returns:
        从环境变量读取后的应用配置对象。
    """
    _load_local_dotenv()
    settings = Settings(
        service_name=os.getenv("PAGENT_SERVICE_NAME", "patent-agent"),
        environment=os.getenv("PAGENT_ENVIRONMENT", "local"),
        log_level=os.getenv("PAGENT_LOG_LEVEL", "INFO"),
        log_format=os.getenv("PAGENT_LOG_FORMAT", "auto"),
        log_include_context=_get_bool_env("PAGENT_LOG_INCLUDE_CONTEXT", True),
        log_max_field_length=int(os.getenv("PAGENT_LOG_MAX_FIELD_LENGTH", "205")),
        log_sample_llm_call=_get_bool_env("PAGENT_LOG_SAMPLE_LLM_CALL", False),
        cot_capture_enabled=_get_bool_env("PAGENT_COT_CAPTURE_ENABLED", False),
        cot_capture_sources=_get_list_env("PAGENT_COT_CAPTURE_SOURCES", ["native_cot", "thought", "reason"]),
        cot_max_chars=int(os.getenv("PAGENT_COT_MAX_CHARS", "1200")),
        cot_sink_path=os.getenv("PAGENT_COT_SINK_PATH", "logs/reasoning.jsonl"),
        cot_require_local_env=_get_bool_env("PAGENT_COT_REQUIRE_LOCAL_ENV", True),
        llm_reasoning_enabled=_get_bool_env("PAGENT_LLM_REASONING_ENABLED", False),
        llm_reasoning_effort=os.getenv("PAGENT_LLM_REASONING_EFFORT"),
        input_max_chars=int(os.getenv("PAGENT_INPUT_MAX_CHARS", "2000")),
        attachment_max_bytes=int(os.getenv("PAGENT_ATTACHMENT_MAX_BYTES", "10485760")),
        attachment_max_count=int(os.getenv("PAGENT_ATTACHMENT_MAX_COUNT", "5")),
        attachment_max_chars=int(os.getenv("PAGENT_ATTACHMENT_MAX_CHARS", "50000")),
        attachment_allowed_types=_get_list_env("PAGENT_ATTACHMENT_ALLOWED_TYPES", [".txt", ".md", ".docx", ".pptx"]),
        attachment_storage_dir=os.getenv("PAGENT_ATTACHMENT_STORAGE_DIR", ".pagent_attachments"),
        allow_network=_get_bool_env("PAGENT_ALLOW_NETWORK", True),
        draft_workspace_dir=os.getenv("PAGENT_DRAFT_WORKSPACE_DIR", ""),
        draft_artifact_max_chars=int(os.getenv("PAGENT_DRAFT_ARTIFACT_MAX_CHARS", "80000")),
        subagent_timeout_seconds=int(os.getenv("PAGENT_SUBAGENT_TIMEOUT_SECONDS", "30")),
        skill_dir=os.getenv("PAGENT_SKILL_DIR", "app/skills_docs"),
        patent_search_top_k=int(os.getenv("PAGENT_PATENT_SEARCH_TOP_K", "10")),
        serpapi_api_key=os.getenv("PAGENT_SERPAPI_API_KEY") or os.getenv("SERPAPI_API_KEY"),
        graph_enabled=_get_bool_env("PAGENT_GRAPH_ENABLED", True),
        graph_checkpoint_dir=os.getenv("PAGENT_GRAPH_CHECKPOINT_DIR", ""),
        graph_parallel=_get_bool_env("PAGENT_GRAPH_PARALLEL", True),
        graph_stage_max_retries=int(os.getenv("PAGENT_GRAPH_STAGE_MAX_RETRIES", "2")),
        graph_interrupt_after_outline=_get_bool_env("PAGENT_GRAPH_INTERRUPT_AFTER_OUTLINE", False),
        graph_node_max_steps=int(os.getenv("PAGENT_GRAPH_NODE_MAX_STEPS", "8")),
        graph_node_step_overrides=os.getenv("PAGENT_GRAPH_NODE_STEP_OVERRIDES", ""),
        llm_base_url=os.getenv("PAGENT_LLM_BASE_URL"),
        llm_model=os.getenv("PAGENT_LLM_MODEL", ""),
        llm_api_key=os.getenv("PAGENT_LLM_API_KEY"),
        llm_temperature=float(os.getenv("PAGENT_LLM_TEMPERATURE", "0.2")),
        llm_max_tokens=int(os.getenv("PAGENT_LLM_MAX_TOKENS", "2048")),
        llm_timeout=float(os.getenv("PAGENT_LLM_TIMEOUT", "30.0")),
        llm_retry_count=int(os.getenv("PAGENT_LLM_RETRY_COUNT", "2")),
        llm_retry_backoff=float(os.getenv("PAGENT_LLM_RETRY_BACKOFF", "0.5")),
        llm_cheap_model=os.getenv("PAGENT_LLM_CHEAP_MODEL"),
        llm_strong_model=os.getenv("PAGENT_LLM_STRONG_MODEL"),
        allow_cloud_sensitive_content=_get_bool_env("PAGENT_ALLOW_CLOUD_SENSITIVE_CONTENT", False),
        redaction_enabled=_get_bool_env("PAGENT_REDACTION_ENABLED", True),
        external_translation_agent_url=os.getenv("PAGENT_EXTERNAL_TRANSLATION_AGENT_URL"),
        memory_enabled=_get_bool_env("PAGENT_MEMORY_ENABLED", True),
        memory_db_path=os.getenv("PAGENT_MEMORY_DB_PATH", "./pagent_memory.db"),
        memory_history_window=int(os.getenv("PAGENT_MEMORY_HISTORY_WINDOW", "6")),
        memory_token_budget=int(os.getenv("PAGENT_MEMORY_TOKEN_BUDGET", "1500")),
        memory_summary_model=os.getenv("PAGENT_MEMORY_SUMMARY_MODEL"),
        retrieval_backend=os.getenv("PAGENT_RETRIEVAL_BACKEND", "qdrant"),
        retrieval_top_k=int(os.getenv("PAGENT_RETRIEVAL_TOP_K", "3")),
        retrieval_max_steps=int(os.getenv("PAGENT_RETRIEVAL_MAX_STEPS", "1")),
        retrieval_token_budget=int(os.getenv("PAGENT_RETRIEVAL_TOKEN_BUDGET", "1000")),
        retrieval_timeout_seconds=int(os.getenv("PAGENT_RETRIEVAL_TIMEOUT_SECONDS", "10")),
        react_policy_driver=os.getenv("PAGENT_REACT_POLICY_DRIVER", "llm"),
        react_max_steps=int(os.getenv("PAGENT_REACT_MAX_STEPS", "4")),
        react_policy_model=os.getenv("PAGENT_REACT_POLICY_MODEL"),
        react_policy_temperature=float(os.getenv("PAGENT_REACT_POLICY_TEMPERATURE", "0.0")),
        react_use_llm_judge=_get_bool_env("PAGENT_REACT_USE_LLM_JUDGE", True),
        react_sufficient_score_threshold=float(os.getenv("PAGENT_REACT_SUFFICIENT_SCORE_THRESHOLD", "0.5")),
        react_observation_digest_chars=int(os.getenv("PAGENT_REACT_OBSERVATION_DIGEST_CHARS", "600")),
        react_reflect_model=os.getenv("PAGENT_REACT_REFLECT_MODEL"),
        react_token_budget=int(os.getenv("PAGENT_REACT_TOKEN_BUDGET", 2000)),
        react_timeout_seconds=int(os.getenv("PAGENT_REACT_TIMEOUT_SECONDS", 30)),
        agentic_enabled=_get_bool_env("PAGENT_AGENTIC_ENABLED", True),
        agentic_external_tools_enabled=_get_bool_env("PAGENT_AGENTIC_EXTERNAL_TOOLS_ENABLED", False),
        agentic_default_tools=os.getenv("PAGENT_AGENTIC_DEFAULT_TOOLS", "kb_retrieval"),
        websearch_enabled=_get_bool_env("PAGENT_WEBSEARCH_ENABLED", False),
        legal_status_enabled=_get_bool_env("PAGENT_LEGAL_STATUS_ENABLED", False),
        official_fee_enabled=_get_bool_env("PAGENT_OFFICIAL_FEE_ENABLED", False),
        retrieval_default_status=os.getenv("PAGENT_RETRIEVAL_DEFAULT_STATUS", "current"),
        retrieval_enable_time_filter=_get_bool_env("PAGENT_RETRIEVAL_ENABLE_TIME_FILTER", True),
        retrieval_fetch_k=int(os.getenv("PAGENT_RETRIEVAL_FETCH_K", "30")),
        retrieval_use_rerank=_get_bool_env("PAGENT_RETRIEVAL_USE_RERANK", False),
        rerank_base_url=os.getenv("PAGENT_RERANK_BASE_URL"),
        rerank_model=os.getenv("PAGENT_RERANK_MODEL", ""),
        rerank_api_key=os.getenv("PAGENT_RERANK_API_KEY"),
        rerank_top_k=_get_optional_int_env("PAGENT_RERANK_TOP_K"),
        retrieval_use_hybrid=_get_bool_env("PAGENT_RETRIEVAL_USE_HYBRID", False),
        sparse_encoder=os.getenv("PAGENT_SPARSE_ENCODER", "local"),
        sparse_base_url=os.getenv("PAGENT_SPARSE_BASE_URL"),
        sparse_model=os.getenv("PAGENT_SPARSE_MODEL", ""),
        hybrid_fusion=os.getenv("PAGENT_HYBRID_FUSION", "rrf"),
        retrieval_use_query_rewrite=_get_bool_env("PAGENT_RETRIEVAL_USE_QUERY_REWRITE", False),
        query_rewrite_backend=os.getenv("PAGENT_QUERY_REWRITE_BACKEND", "llm"),
        query_rewrite_mode=os.getenv("PAGENT_QUERY_REWRITE_MODE", "multi"),
        query_rewrite_count=int(os.getenv("PAGENT_QUERY_REWRITE_COUNT", "3")),
        query_rewrite_model=os.getenv("PAGENT_QUERY_REWRITE_MODEL"),
        query_rewrite_temperature=float(os.getenv("PAGENT_QUERY_REWRITE_TEMPERATURE", "0.3")),
        law_stale_days=int(os.getenv("PAGENT_LAW_STALE_DAYS", "365")),
        qdrant_url=os.getenv("PAGENT_QDRANT_URL"),
        qdrant_api_key=os.getenv("PAGENT_QDRANT_API_KEY"),
        qdrant_collection=os.getenv("PAGENT_QDRANT_COLLECTION", "patent_kb"),
        embedding_base_url=os.getenv("PAGENT_EMBEDDING_BASE_URL"),
        embedding_vector_size=int(os.getenv("PAGENT_EMBEDDING_VECTOR_SIZE", "1024")),
        embedding_model=os.getenv("PAGENT_EMBEDDING_MODEL", ""),
        embedding_api_key=os.getenv("PAGENT_EMBEDDING_API_KEY"),
    )
    if settings.input_max_chars >= settings.llm_max_tokens:
        logging.getLogger(__name__).warning(
            "Agent 输入上限不应大于或等于 LLM 输出 token 上限",
            extra={
                "event": "config_warning",
                "fields": {"input_max_chars": settings.input_max_chars, "llm_max_tokens": settings.llm_max_tokens},
            },
        )
    return settings
