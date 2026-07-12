from pathlib import Path

import pytest

from app.core.config import Settings
from app.tools import file_extract
from app.tools.file_extract import AttachmentExtractionError, FileExtractTool, extract_document


class FakeHTTPResponse:
    """测试用 HTTP 响应。"""

    def __init__(self, body: bytes, *, url: str = "https://example.com/cache.pdf", content_type: str = "application/pdf") -> None:
        """初始化响应。"""
        self.body = body
        self.url = url
        self.headers = {"Content-Type": content_type, "Content-Length": str(len(body))}

    def __enter__(self):
        """进入上下文。"""
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        """退出上下文。"""
        return None

    def read(self, size: int = -1) -> bytes:
        """读取响应体。"""
        return self.body if size < 0 else self.body[:size]

    def geturl(self) -> str:
        """返回最终 URL。"""
        return self.url


def test_extract_pdf_uses_pdf_text_extractor(monkeypatch, tmp_path) -> None:
    """PDF 文件应抽取文本并按 text 格式返回。"""
    path = tmp_path / "交底书.pdf"
    path.write_bytes(b"%PDF")
    monkeypatch.setattr(file_extract, "_extract_pdf_text", lambda file_path: "PDF 正文")

    result = extract_document(path, settings=Settings())

    assert result.text == "PDF 正文"
    assert result.format == "text"


def test_extract_pdf_empty_returns_empty_extraction(monkeypatch, tmp_path) -> None:
    """扫描件或空 PDF 应返回 empty_extraction 错误。"""
    path = tmp_path / "扫描件.pdf"
    path.write_bytes(b"%PDF")
    monkeypatch.setattr(file_extract, "_extract_pdf_text", lambda file_path: " ")

    with pytest.raises(AttachmentExtractionError, match="empty_extraction"):
        extract_document(path, settings=Settings())


def test_file_extract_url_requires_network_enabled() -> None:
    """URL 抽取应受 allow_network 门控。"""
    tool = FileExtractTool(Settings(allow_network=False), project_id="case-a")

    observation = tool.run({"url": "https://example.com/cache.pdf"})

    assert observation.error == "network_disabled"


def test_file_extract_rejects_private_ip_url(monkeypatch) -> None:
    """URL 抽取应拒绝解析到私网地址的目标。"""
    monkeypatch.setattr(file_extract.socket, "getaddrinfo", lambda *args, **kwargs: [(None, None, None, None, ("127.0.0.1", 443))])
    tool = FileExtractTool(Settings(allow_network=True), project_id="case-a")

    observation = tool.run({"url": "https://example.com/cache.pdf"})

    assert observation.error == "ssrf_blocked"


def test_file_extract_downloads_https_url_and_caches_by_project(monkeypatch, tmp_path) -> None:
    """URL 抽取应下载到临时目录并按 project_id + URL hash 缓存。"""
    calls = []
    monkeypatch.setattr(file_extract.socket, "getaddrinfo", lambda *args, **kwargs: [(None, None, None, None, ("93.184.216.34", 443))])
    monkeypatch.setattr(file_extract.tempfile, "gettempdir", lambda: str(tmp_path))
    monkeypatch.setattr(file_extract, "_extract_pdf_text", lambda file_path: "URL PDF 正文")

    def fake_urlopen(request, timeout):
        """返回测试 PDF 响应。"""
        calls.append((request.full_url, timeout))
        return FakeHTTPResponse(b"%PDF content")

    monkeypatch.setattr(file_extract.request, "urlopen", fake_urlopen)
    tool = FileExtractTool(Settings(allow_network=True), project_id="case-a")

    first = tool.run({"url": "https://example.com/cache.pdf"})
    second = tool.run({"url": "https://example.com/cache.pdf"})
    other_project = FileExtractTool(Settings(allow_network=True), project_id="case-b").run({"url": "https://example.com/cache.pdf"})

    assert first.error is None
    assert first.evidence[0]["content"] == "URL PDF 正文"
    assert second.error is None
    assert other_project.error is None
    assert len(calls) == 2
    assert all(not Path(item["source_path"]).exists() for item in first.evidence + second.evidence + other_project.evidence)


def test_file_extract_rechecks_redirect_target(monkeypatch) -> None:
    """URL 重定向后应复校验最终地址。"""
    monkeypatch.setattr(file_extract.socket, "getaddrinfo", lambda host, *args, **kwargs: [(None, None, None, None, ("127.0.0.1" if host == "127.0.0.1" else "93.184.216.34", 443))])
    monkeypatch.setattr(file_extract.request, "urlopen", lambda request, timeout: FakeHTTPResponse(b"x", url="https://127.0.0.1/a.pdf"))
    tool = FileExtractTool(Settings(allow_network=True), project_id="case-a")

    observation = tool.run({"url": "https://example.com/redirect.pdf"})

    assert observation.error == "ssrf_blocked"


def test_file_extract_rejects_unsupported_content_type(monkeypatch) -> None:
    """URL 抽取应限制响应 content-type。"""
    monkeypatch.setattr(file_extract.socket, "getaddrinfo", lambda *args, **kwargs: [(None, None, None, None, ("93.184.216.34", 443))])
    monkeypatch.setattr(file_extract.request, "urlopen", lambda request, timeout: FakeHTTPResponse(b"html", content_type="text/html"))
    tool = FileExtractTool(Settings(allow_network=True), project_id="case-a")

    observation = tool.run({"url": "https://example.com/html.pdf"})

    assert observation.error == "unsupported_content_type"
