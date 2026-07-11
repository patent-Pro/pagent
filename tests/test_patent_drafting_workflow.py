from app.services.agent_dispatch_service import AgentDispatchService


class RecordingGraphRunner:
    """记录 graph drafting runner 调用的测试替身。"""

    def __init__(self) -> None:
        """初始化调用记录。"""
        self.calls: list[dict] = []

    def __call__(self, **kwargs):
        """记录调用参数并返回 graph 兼容输出。"""
        self.calls.append(kwargs)
        return {
            "status": "success",
            "complete_patent_md": "# Graph 完整专利文书",
            "summary_report_md": "Graph 汇总",
            "drafting_incomplete": False,
            "trace_events": [{"event": "drafting_graph_stage_completed", "data": {"stage": "input_parser"}}],
        }


def test_patent_drafting_workflow_uses_graph_by_default(tmp_path, monkeypatch) -> None:
    """patent_drafting 默认应走 R13 graph 链路并保留 trace。"""
    from app.core.config import Settings

    runner = RecordingGraphRunner()
    monkeypatch.setattr(
        "app.services.agent_dispatch_service.get_settings",
        lambda: Settings(draft_workspace_dir=str(tmp_path), react_max_steps=8, react_token_budget=2000, react_timeout_seconds=5),
    )
    monkeypatch.setattr("app.services.agent_dispatch_service.run_patent_drafting_graph", runner)
    service = AgentDispatchService()

    result = service.dispatch("请根据一种夹爪控制方法生成专利文书")

    assert result["status"] == "success"
    assert result["intent"] == "patent_drafting"
    assert result["workflow"] == "patent_drafting"
    assert result["complete_patent_md"] == "# Graph 完整专利文书"
    assert result["drafting_incomplete"] is False
    assert runner.calls[0]["raw_input"] == "请根据一种夹爪控制方法生成专利文书"
    assert runner.calls[0]["documents"] == []
    assert "drafting_graph_stage_completed" in [event["event"] for event in result["trace"]]


def test_patent_drafting_workflow_generates_markdown_artifacts_when_graph_disabled(tmp_path, monkeypatch) -> None:
    """关闭 graph 时 patent_drafting 应回退旧 Leader 链路。"""
    from app.core.config import Settings

    monkeypatch.setattr(
        "app.services.agent_dispatch_service.get_settings",
        lambda: Settings(
            draft_workspace_dir=str(tmp_path),
            react_max_steps=8,
            react_token_budget=2000,
            react_timeout_seconds=5,
            graph_enabled=False,
        ),
    )
    service = AgentDispatchService()

    result = service.dispatch("请根据一种夹爪控制方法生成专利文书")

    assert result["status"] == "success"
    assert result["intent"] == "patent_drafting"
    assert result["workflow"] == "patent_drafting"
    assert result["abstract_md"].startswith("# 摘要")
    assert result["claims_md"].startswith("# 权利要求")
    assert result["description_md"].startswith("# 说明书")
    assert result["figures_md"].startswith("# 附图说明")
    assert result["complete_patent_md"].startswith("# 完整专利文书")
    assert result["drafting_incomplete"] is False


def test_patent_drafting_workflow_consumes_uploaded_documents(tmp_path, monkeypatch) -> None:
    """patent_drafting 应复用 R10 附件 documents 作为输入数据。"""
    from app.core.config import Settings
    from app.services.attachment_service import AttachmentService

    settings = Settings(
        attachment_storage_dir=str(tmp_path / "attachments"),
        draft_workspace_dir=str(tmp_path / "drafts"),
        react_max_steps=8,
        react_token_budget=2000,
        react_timeout_seconds=5,
    )
    attachment_id = AttachmentService(settings=settings).save_upload(
        "交底书.txt",
        "text/plain",
        "附件技术交底".encode("utf-8"),
        "invention_disclosure",
    )["attachment_id"]
    runner = RecordingGraphRunner()
    monkeypatch.setattr("app.services.agent_dispatch_service.get_settings", lambda: settings)
    monkeypatch.setattr("app.services.agent_dispatch_service.run_patent_drafting_graph", runner)

    result = AgentDispatchService().dispatch("请生成专利文书", attachment_ids=[attachment_id])

    assert result["status"] == "success"
    assert runner.calls[0]["documents"][0]["text"] == "附件技术交底"
    assert "attachment_injected" in [event["event"] for event in result["trace"]]
