import json
import logging

from app.core.config import Settings, get_settings
from app.core.logging import JsonLineFormatter, configure_logging


def test_default_settings_use_safe_local_values() -> None:
    """默认配置应使用安全的本地占位值。"""
    settings = Settings()

    assert settings.service_name == "patent-agent"
    assert settings.environment == "local"
    assert settings.log_format == "auto"
    assert settings.log_include_context is True
    assert settings.log_max_field_length == 205
    assert settings.log_sample_llm_call is False
    assert settings.cot_capture_enabled is False
    assert settings.cot_capture_sources == ["native_cot", "thought", "reason"]
    assert settings.cot_max_chars == 1200
    assert settings.cot_sink_path == "logs/reasoning.jsonl"
    assert settings.cot_require_local_env is True
    assert settings.llm_reasoning_enabled is False
    assert settings.llm_reasoning_effort is None
    assert settings.input_max_chars == 2000
    assert settings.attachment_max_bytes == 10485760
    assert settings.attachment_max_count == 5
    assert settings.attachment_max_chars == 50000
    assert settings.attachment_allowed_types == [".txt", ".md", ".docx", ".pptx"]
    assert settings.attachment_storage_dir == ".pagent_attachments"
    assert settings.allow_network is True
    assert settings.draft_workspace_dir == ""
    assert settings.draft_artifact_max_chars == 80000
    assert settings.subagent_timeout_seconds == 30
    assert settings.skill_dir == "app/skills_docs"
    assert settings.patent_search_top_k == 10
    assert settings.serpapi_api_key is None
    assert settings.graph_enabled is True
    assert settings.graph_checkpoint_dir == ""
    assert settings.graph_parallel is True
    assert settings.graph_stage_max_retries == 2
    assert settings.graph_interrupt_after_outline is False
    assert settings.graph_node_max_steps == 8
    assert settings.graph_node_step_overrides == ""
    assert settings.llm_api_key is None
    assert settings.llm_base_url is None
    assert settings.llm_model == ""
    assert settings.llm_temperature == 0.2
    assert settings.llm_max_tokens == 2048
    assert settings.llm_timeout == 30.0
    assert settings.llm_retry_count == 2
    assert settings.llm_retry_backoff == 0.5
    assert settings.allow_cloud_sensitive_content is False
    assert settings.redaction_enabled is True
    assert settings.external_translation_agent_url is None
    assert settings.memory_enabled is True
    assert settings.memory_db_path == "./pagent_memory.db"
    assert settings.memory_history_window == 6
    assert settings.memory_token_budget == 1500
    assert settings.memory_summary_model is None
    assert settings.retrieval_backend == "qdrant"
    assert settings.retrieval_top_k == 3
    assert settings.retrieval_max_steps == 1
    assert settings.retrieval_token_budget == 1000
    assert settings.retrieval_timeout_seconds == 10
    assert settings.react_policy_driver == "llm"
    assert settings.react_max_steps == 4
    assert settings.react_policy_model is None
    assert settings.react_policy_temperature == 0.0
    assert settings.react_use_llm_judge is True
    assert settings.react_sufficient_score_threshold == 0.5
    assert settings.react_observation_digest_chars == 600
    assert settings.react_reflect_model is None
    assert settings.react_token_budget == 1000
    assert settings.react_timeout_seconds == 10
    assert settings.agentic_enabled is True
    assert settings.agentic_external_tools_enabled is False
    assert settings.agentic_default_tools == "kb_retrieval"
    assert settings.websearch_enabled is False
    assert settings.legal_status_enabled is False
    assert settings.official_fee_enabled is False
    assert settings.retrieval_default_status == "current"
    assert settings.retrieval_enable_time_filter is True
    assert settings.retrieval_fetch_k == 30
    assert settings.retrieval_use_rerank is False
    assert settings.rerank_base_url is None
    assert settings.rerank_model == ""
    assert settings.rerank_api_key is None
    assert settings.rerank_top_k is None
    assert settings.retrieval_use_hybrid is False
    assert settings.sparse_encoder == "local"
    assert settings.sparse_base_url is None
    assert settings.sparse_model == ""
    assert settings.hybrid_fusion == "rrf"
    assert settings.retrieval_use_query_rewrite is False
    assert settings.query_rewrite_backend == "llm"
    assert settings.query_rewrite_mode == "multi"
    assert settings.query_rewrite_count == 3
    assert settings.query_rewrite_model is None
    assert settings.query_rewrite_temperature == 0.3
    assert settings.law_stale_days == 365
    assert settings.qdrant_url is None
    assert settings.qdrant_api_key is None
    assert settings.qdrant_collection == "patent_kb"
    assert settings.embedding_base_url is None
    assert settings.embedding_vector_size == 1024
    assert settings.embedding_model == ""
    assert settings.embedding_api_key is None


def test_settings_read_llm_values_from_dotenv_when_not_testing(monkeypatch, tmp_path) -> None:
    """本地 .env 应能提供 LLM 配置,便于开发时保存私有 API Key。"""
    dotenv_path = tmp_path / ".env"
    dotenv_path.write_text(
        "PAGENT_LLM_BASE_URL=https://llm.example.test/v1\n"
        "PAGENT_LLM_MODEL=test-model\n"
        "PAGENT_LLM_API_KEY=sk-test-secret\n",
        encoding="utf-8",
    )
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)
    monkeypatch.delenv("PAGENT_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("PAGENT_LLM_MODEL", raising=False)
    monkeypatch.delenv("PAGENT_LLM_API_KEY", raising=False)
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.llm_base_url == "https://llm.example.test/v1"
    assert settings.llm_model == "test-model"
    assert settings.llm_api_key == "sk-test-secret"
    get_settings.cache_clear()


def test_settings_read_llm_values_from_environment(monkeypatch) -> None:
    """LLM 配置应从环境变量读取。"""
    monkeypatch.setenv("PAGENT_LLM_BASE_URL", "https://llm.example.test/v1")
    monkeypatch.setenv("PAGENT_LLM_MODEL", "test-model")
    monkeypatch.setenv("PAGENT_LLM_API_KEY", "sk-test-secret")
    monkeypatch.setenv("PAGENT_LOG_FORMAT", "pretty")
    monkeypatch.setenv("PAGENT_LOG_INCLUDE_CONTEXT", "false")
    monkeypatch.setenv("PAGENT_LOG_MAX_FIELD_LENGTH", "128")
    monkeypatch.setenv("PAGENT_LOG_SAMPLE_LLM_CALL", "true")
    monkeypatch.setenv("PAGENT_COT_CAPTURE_ENABLED", "true")
    monkeypatch.setenv("PAGENT_COT_CAPTURE_SOURCES", "native_cot,reason")
    monkeypatch.setenv("PAGENT_COT_MAX_CHARS", "640")
    monkeypatch.setenv("PAGENT_COT_SINK_PATH", "logs/custom_reasoning.jsonl")
    monkeypatch.setenv("PAGENT_COT_REQUIRE_LOCAL_ENV", "false")
    monkeypatch.setenv("PAGENT_LLM_REASONING_ENABLED", "true")
    monkeypatch.setenv("PAGENT_LLM_REASONING_EFFORT", "high")
    monkeypatch.setenv("PAGENT_INPUT_MAX_CHARS", "321")
    monkeypatch.setenv("PAGENT_ATTACHMENT_MAX_BYTES", "2048")
    monkeypatch.setenv("PAGENT_ATTACHMENT_MAX_COUNT", "3")
    monkeypatch.setenv("PAGENT_ATTACHMENT_MAX_CHARS", "4096")
    monkeypatch.setenv("PAGENT_ATTACHMENT_ALLOWED_TYPES", ".txt,.md")
    monkeypatch.setenv("PAGENT_ATTACHMENT_STORAGE_DIR", "custom_attachments")
    monkeypatch.setenv("PAGENT_ALLOW_NETWORK", "false")
    monkeypatch.setenv("PAGENT_DRAFT_WORKSPACE_DIR", "custom_drafts")
    monkeypatch.setenv("PAGENT_DRAFT_ARTIFACT_MAX_CHARS", "12345")
    monkeypatch.setenv("PAGENT_SUBAGENT_TIMEOUT_SECONDS", "17")
    monkeypatch.setenv("PAGENT_SKILL_DIR", "custom_skills")
    monkeypatch.setenv("PAGENT_PATENT_SEARCH_TOP_K", "7")
    monkeypatch.setenv("PAGENT_SERPAPI_API_KEY", "serpapi-secret")
    monkeypatch.setenv("PAGENT_GRAPH_ENABLED", "false")
    monkeypatch.setenv("PAGENT_GRAPH_CHECKPOINT_DIR", "graph_checkpoints")
    monkeypatch.setenv("PAGENT_GRAPH_PARALLEL", "false")
    monkeypatch.setenv("PAGENT_GRAPH_STAGE_MAX_RETRIES", "0")
    monkeypatch.setenv("PAGENT_GRAPH_INTERRUPT_AFTER_OUTLINE", "true")
    monkeypatch.setenv("PAGENT_GRAPH_NODE_MAX_STEPS", "0")
    monkeypatch.setenv("PAGENT_GRAPH_NODE_STEP_OVERRIDES", "patent_searcher=12,description_writer_part2=16")
    monkeypatch.setenv("PAGENT_LLM_TEMPERATURE", "0.3")
    monkeypatch.setenv("PAGENT_LLM_MAX_TOKENS", "1024")
    monkeypatch.setenv("PAGENT_LLM_TIMEOUT", "12.5")
    monkeypatch.setenv("PAGENT_LLM_RETRY_COUNT", "4")
    monkeypatch.setenv("PAGENT_LLM_RETRY_BACKOFF", "0.75")
    monkeypatch.setenv("PAGENT_LLM_CHEAP_MODEL", "cheap-model")
    monkeypatch.setenv("PAGENT_LLM_STRONG_MODEL", "strong-model")
    monkeypatch.setenv("PAGENT_ALLOW_CLOUD_SENSITIVE_CONTENT", "true")
    monkeypatch.setenv("PAGENT_MEMORY_ENABLED", "false")
    monkeypatch.setenv("PAGENT_MEMORY_DB_PATH", "./custom_memory.sqlite3")
    monkeypatch.setenv("PAGENT_MEMORY_HISTORY_WINDOW", "8")
    monkeypatch.setenv("PAGENT_MEMORY_TOKEN_BUDGET", "2000")
    monkeypatch.setenv("PAGENT_MEMORY_SUMMARY_MODEL", "summary-model")
    monkeypatch.setenv("PAGENT_RETRIEVAL_BACKEND", "qdrant")
    monkeypatch.setenv("PAGENT_RETRIEVAL_TOP_K", "5")
    monkeypatch.setenv("PAGENT_RETRIEVAL_MAX_STEPS", "2")
    monkeypatch.setenv("PAGENT_RETRIEVAL_TOKEN_BUDGET", "300")
    monkeypatch.setenv("PAGENT_RETRIEVAL_TIMEOUT_SECONDS", "7")
    monkeypatch.setenv("PAGENT_REACT_POLICY_DRIVER", "heuristic")
    monkeypatch.setenv("PAGENT_REACT_MAX_STEPS", "6")
    monkeypatch.setenv("PAGENT_REACT_POLICY_MODEL", "policy-model")
    monkeypatch.setenv("PAGENT_REACT_POLICY_TEMPERATURE", "0.1")
    monkeypatch.setenv("PAGENT_REACT_USE_LLM_JUDGE", "false")
    monkeypatch.setenv("PAGENT_REACT_SUFFICIENT_SCORE_THRESHOLD", "0.7")
    monkeypatch.setenv("PAGENT_REACT_OBSERVATION_DIGEST_CHARS", "320")
    monkeypatch.setenv("PAGENT_REACT_REFLECT_MODEL", "reflect-model")
    monkeypatch.setenv("PAGENT_REACT_TOKEN_BUDGET", "450")
    monkeypatch.setenv("PAGENT_REACT_TIMEOUT_SECONDS", "9")
    monkeypatch.setenv("PAGENT_AGENTIC_ENABLED", "false")
    monkeypatch.setenv("PAGENT_AGENTIC_EXTERNAL_TOOLS_ENABLED", "true")
    monkeypatch.setenv("PAGENT_AGENTIC_DEFAULT_TOOLS", "kb_retrieval,websearch")
    monkeypatch.setenv("PAGENT_WEBSEARCH_ENABLED", "true")
    monkeypatch.setenv("PAGENT_LEGAL_STATUS_ENABLED", "true")
    monkeypatch.setenv("PAGENT_OFFICIAL_FEE_ENABLED", "true")
    monkeypatch.setenv("PAGENT_RETRIEVAL_DEFAULT_STATUS", "superseded")
    monkeypatch.setenv("PAGENT_RETRIEVAL_ENABLE_TIME_FILTER", "false")
    monkeypatch.setenv("PAGENT_RETRIEVAL_FETCH_K", "40")
    monkeypatch.setenv("PAGENT_RETRIEVAL_USE_RERANK", "true")
    monkeypatch.setenv("PAGENT_RERANK_BASE_URL", "https://rerank.example.test")
    monkeypatch.setenv("PAGENT_RERANK_MODEL", "rerank-model")
    monkeypatch.setenv("PAGENT_RERANK_API_KEY", "rerank-secret")
    monkeypatch.setenv("PAGENT_RERANK_TOP_K", "4")
    monkeypatch.setenv("PAGENT_RETRIEVAL_USE_HYBRID", "true")
    monkeypatch.setenv("PAGENT_SPARSE_ENCODER", "fastembed")
    monkeypatch.setenv("PAGENT_SPARSE_BASE_URL", "https://sparse.example.test")
    monkeypatch.setenv("PAGENT_SPARSE_MODEL", "Qdrant/bm42-all-minilm-l6-v2-attentions")
    monkeypatch.setenv("PAGENT_HYBRID_FUSION", "rrf")
    monkeypatch.setenv("PAGENT_RETRIEVAL_USE_QUERY_REWRITE", "true")
    monkeypatch.setenv("PAGENT_QUERY_REWRITE_BACKEND", "service")
    monkeypatch.setenv("PAGENT_QUERY_REWRITE_MODE", "hyde")
    monkeypatch.setenv("PAGENT_QUERY_REWRITE_COUNT", "5")
    monkeypatch.setenv("PAGENT_QUERY_REWRITE_MODEL", "rewrite-model")
    monkeypatch.setenv("PAGENT_QUERY_REWRITE_TEMPERATURE", "0.4")
    monkeypatch.setenv("PAGENT_LAW_STALE_DAYS", "180")
    monkeypatch.setenv("PAGENT_QDRANT_URL", "http://qdrant.example.test")
    monkeypatch.setenv("PAGENT_QDRANT_API_KEY", "qdrant-secret")
    monkeypatch.setenv("PAGENT_QDRANT_COLLECTION", "custom_kb")
    monkeypatch.setenv("PAGENT_EMBEDDING_BASE_URL", "https://embedding.example.test/v1")
    monkeypatch.setenv("PAGENT_EMBEDDING_VECTOR_SIZE", "1536")
    monkeypatch.setenv("PAGENT_EMBEDDING_MODEL", "embedding-model")
    monkeypatch.setenv("PAGENT_EMBEDDING_API_KEY", "embedding-secret")
    get_settings.cache_clear()

    settings = get_settings()

    assert settings.llm_base_url == "https://llm.example.test/v1"
    assert settings.llm_model == "test-model"
    assert settings.llm_api_key == "sk-test-secret"
    assert settings.log_format == "pretty"
    assert settings.log_include_context is False
    assert settings.log_max_field_length == 128
    assert settings.log_sample_llm_call is True
    assert settings.cot_capture_enabled is True
    assert settings.cot_capture_sources == ["native_cot", "reason"]
    assert settings.cot_max_chars == 640
    assert settings.cot_sink_path == "logs/custom_reasoning.jsonl"
    assert settings.cot_require_local_env is False
    assert settings.llm_reasoning_enabled is True
    assert settings.llm_reasoning_effort == "high"
    assert settings.input_max_chars == 321
    assert settings.attachment_max_bytes == 2048
    assert settings.attachment_max_count == 3
    assert settings.attachment_max_chars == 4096
    assert settings.attachment_allowed_types == [".txt", ".md"]
    assert settings.attachment_storage_dir == "custom_attachments"
    assert settings.allow_network is False
    assert settings.draft_workspace_dir == "custom_drafts"
    assert settings.draft_artifact_max_chars == 12345
    assert settings.subagent_timeout_seconds == 17
    assert settings.skill_dir == "custom_skills"
    assert settings.patent_search_top_k == 7
    assert settings.serpapi_api_key == "serpapi-secret"
    assert settings.graph_enabled is False
    assert settings.graph_checkpoint_dir == "graph_checkpoints"
    assert settings.graph_parallel is False
    assert settings.graph_stage_max_retries == 0
    assert settings.graph_interrupt_after_outline is True
    assert settings.graph_node_max_steps == 0
    assert settings.graph_node_step_overrides == "patent_searcher=12,description_writer_part2=16"
    assert settings.llm_temperature == 0.3
    assert settings.llm_max_tokens == 1024
    assert settings.llm_timeout == 12.5
    assert settings.llm_retry_count == 4
    assert settings.llm_retry_backoff == 0.75
    assert settings.llm_cheap_model == "cheap-model"
    assert settings.llm_strong_model == "strong-model"
    assert settings.allow_cloud_sensitive_content is True
    assert settings.memory_enabled is False
    assert settings.memory_db_path == "./custom_memory.sqlite3"
    assert settings.memory_history_window == 8
    assert settings.memory_token_budget == 2000
    assert settings.memory_summary_model == "summary-model"
    assert settings.retrieval_backend == "qdrant"
    assert settings.retrieval_top_k == 5
    assert settings.retrieval_max_steps == 2
    assert settings.retrieval_token_budget == 300
    assert settings.retrieval_timeout_seconds == 7
    assert settings.react_policy_driver == "heuristic"
    assert settings.react_max_steps == 6
    assert settings.react_policy_model == "policy-model"
    assert settings.react_policy_temperature == 0.1
    assert settings.react_use_llm_judge is False
    assert settings.react_sufficient_score_threshold == 0.7
    assert settings.react_observation_digest_chars == 320
    assert settings.react_reflect_model == "reflect-model"
    assert settings.react_token_budget == 450
    assert settings.react_timeout_seconds == 9
    assert settings.agentic_enabled is False
    assert settings.agentic_external_tools_enabled is True
    assert settings.agentic_default_tools == "kb_retrieval,websearch"
    assert settings.websearch_enabled is True
    assert settings.legal_status_enabled is True
    assert settings.official_fee_enabled is True
    assert settings.retrieval_default_status == "superseded"
    assert settings.retrieval_enable_time_filter is False
    assert settings.retrieval_fetch_k == 40
    assert settings.retrieval_use_rerank is True
    assert settings.rerank_base_url == "https://rerank.example.test"
    assert settings.rerank_model == "rerank-model"
    assert settings.rerank_api_key == "rerank-secret"
    assert settings.rerank_top_k == 4
    assert settings.retrieval_use_hybrid is True
    assert settings.sparse_encoder == "fastembed"
    assert settings.sparse_base_url == "https://sparse.example.test"
    assert settings.sparse_model == "Qdrant/bm42-all-minilm-l6-v2-attentions"
    assert settings.hybrid_fusion == "rrf"
    assert settings.retrieval_use_query_rewrite is True
    assert settings.query_rewrite_backend == "service"
    assert settings.query_rewrite_mode == "hyde"
    assert settings.query_rewrite_count == 5
    assert settings.query_rewrite_model == "rewrite-model"
    assert settings.query_rewrite_temperature == 0.4
    assert settings.law_stale_days == 180
    assert settings.qdrant_url == "http://qdrant.example.test"
    assert settings.qdrant_api_key == "qdrant-secret"
    assert settings.qdrant_collection == "custom_kb"
    assert settings.embedding_base_url == "https://embedding.example.test/v1"
    assert settings.embedding_vector_size == 1536
    assert settings.embedding_model == "embedding-model"
    assert settings.embedding_api_key == "embedding-secret"
    get_settings.cache_clear()


def test_settings_do_not_expose_secret_values() -> None:
    """配置序列化结果不应暴露密钥字段。"""
    settings = Settings(
        llm_api_key="secret-value",
        qdrant_api_key="qdrant-secret",
        embedding_api_key="embedding-secret",
        rerank_api_key="rerank-secret",
        serpapi_api_key="serpapi-secret",
    )

    public_values = settings.to_public_dict()

    assert "llm_api_key" not in public_values
    assert "qdrant_api_key" not in public_values
    assert "embedding_api_key" not in public_values
    assert "rerank_api_key" not in public_values
    assert "serpapi_api_key" not in public_values
    assert "secret-value" not in str(public_values)
    assert "qdrant-secret" not in str(public_values)
    assert "embedding-secret" not in str(public_values)
    assert "rerank-secret" not in str(public_values)
    assert "serpapi-secret" not in str(public_values)
    assert public_values["log_format"] == "auto"
    assert public_values["log_include_context"] == "True"
    assert public_values["log_max_field_length"] == "205"
    assert public_values["log_sample_llm_call"] == "False"
    assert public_values["cot_capture_enabled"] == "False"
    assert public_values["cot_capture_sources"] == "native_cot,thought,reason"
    assert public_values["cot_max_chars"] == "1200"
    assert public_values["cot_sink_path"] == "logs/reasoning.jsonl"
    assert public_values["cot_require_local_env"] == "True"
    assert public_values["llm_reasoning_enabled"] == "False"
    assert public_values["llm_reasoning_effort"] is None
    assert public_values["draft_workspace_dir"] == ""
    assert public_values["draft_artifact_max_chars"] == "80000"
    assert public_values["subagent_timeout_seconds"] == "30"
    assert public_values["skill_dir"] == "app/skills_docs"
    assert public_values["patent_search_top_k"] == "10"
    assert public_values["graph_enabled"] == "True"
    assert public_values["graph_checkpoint_dir"] == ""
    assert public_values["graph_parallel"] == "True"
    assert public_values["graph_stage_max_retries"] == "2"
    assert public_values["graph_interrupt_after_outline"] == "False"
    assert public_values["graph_node_max_steps"] == "8"
    assert public_values["graph_node_step_overrides"] == ""
    assert public_values["memory_enabled"] == "True"
    assert public_values["memory_db_path"] == "./pagent_memory.db"
    assert public_values["memory_history_window"] == "6"
    assert public_values["memory_token_budget"] == "1500"
    assert public_values["memory_summary_model"] is None
    assert public_values["retrieval_backend"] == "qdrant"
    assert public_values["retrieval_top_k"] == "3"
    assert public_values["retrieval_max_steps"] == "1"
    assert public_values["retrieval_token_budget"] == "1000"
    assert public_values["retrieval_timeout_seconds"] == "10"
    assert public_values["react_policy_driver"] == "llm"
    assert public_values["react_max_steps"] == "4"
    assert public_values["react_policy_model"] is None
    assert public_values["react_policy_temperature"] == "0.0"
    assert public_values["react_use_llm_judge"] == "True"
    assert public_values["react_sufficient_score_threshold"] == "0.5"
    assert public_values["react_observation_digest_chars"] == "600"
    assert public_values["react_reflect_model"] is None
    assert public_values["react_token_budget"] == "1000"
    assert public_values["react_timeout_seconds"] == "10"
    assert public_values["agentic_enabled"] == "True"
    assert public_values["agentic_external_tools_enabled"] == "False"
    assert public_values["agentic_default_tools"] == "kb_retrieval"
    assert public_values["websearch_enabled"] == "False"
    assert public_values["legal_status_enabled"] == "False"
    assert public_values["official_fee_enabled"] == "False"
    assert public_values["retrieval_default_status"] == "current"
    assert public_values["retrieval_enable_time_filter"] == "True"
    assert public_values["retrieval_fetch_k"] == "30"
    assert public_values["retrieval_use_rerank"] == "False"
    assert public_values["rerank_base_url"] is None
    assert public_values["rerank_model"] == ""
    assert public_values["rerank_top_k"] is None
    assert public_values["retrieval_use_hybrid"] == "False"
    assert public_values["sparse_encoder"] == "local"
    assert public_values["sparse_base_url"] is None
    assert public_values["sparse_model"] == ""
    assert public_values["hybrid_fusion"] == "rrf"
    fastembed_values = Settings(sparse_encoder="fastembed", sparse_model="Qdrant/bm25").to_public_dict()
    assert fastembed_values["sparse_encoder"] == "fastembed"
    assert fastembed_values["sparse_model"] == "Qdrant/bm25"
    assert public_values["retrieval_use_query_rewrite"] == "False"
    assert public_values["query_rewrite_backend"] == "llm"
    assert public_values["query_rewrite_mode"] == "multi"
    assert public_values["query_rewrite_count"] == "3"
    assert public_values["query_rewrite_model"] is None
    assert public_values["query_rewrite_temperature"] == "0.3"
    assert public_values["law_stale_days"] == "365"
    assert public_values["qdrant_url"] is None
    assert public_values["qdrant_collection"] == "patent_kb"
    assert public_values["embedding_base_url"] is None
    assert public_values["embedding_vector_size"] == "1024"
    assert public_values["embedding_model"] == ""


def test_json_line_formatter_outputs_required_fields() -> None:
    """JSON Lines 日志格式应包含稳定基础字段。"""
    formatter = JsonLineFormatter(service="patent-agent", environment="local")
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="服务已启动",
        args=(),
        exc_info=None,
    )
    record.event = "service_started"

    payload = json.loads(formatter.format(record))

    assert payload["level"] == "INFO"
    assert payload["service"] == "patent-agent"
    assert payload["environment"] == "local"
    assert payload["logger"] == "app.test"
    assert payload["event"] == "service_started"
    assert payload["message"] == "服务已启动"
    assert "timestamp" in payload


def test_configure_logging_installs_pretty_formatter_for_local_auto() -> None:
    """本地 auto 模式应为 root logger 安装 pretty formatter。"""
    from app.core.logging import PrettyFormatter

    logger = configure_logging(Settings())

    assert logger.handlers
    assert isinstance(logger.handlers[0].formatter, PrettyFormatter)
