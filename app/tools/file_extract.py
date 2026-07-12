import hashlib
import ipaddress
import re
import socket
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal
from urllib import request
from urllib.parse import urlparse

from app.core.config import Settings, get_settings
from app.orchestrator.react_loop import ToolObservation
from app.tools.office_to_md import OfficeConversionError, convert_docx_to_markdown, convert_pptx_to_markdown


class AttachmentExtractionError(Exception):
    """附件文本抽取失败。"""


_MAX_URL_BYTES = 20 * 1024 * 1024
_URL_TIMEOUT_SECONDS = 10
_ALLOWED_URL_CONTENT_TYPES = {"application/pdf", "text/plain", "text/markdown", "text/x-markdown"}


@dataclass(frozen=True)
class ExtractedDocument:
    """附件抽取结果。

    Args:
        text: 抽取并归一化后的正文。
        format: 正文格式,text 或 markdown。
        chars: 正文字符数。
        truncated: 是否因字符上限被截断。
        media: 媒体元数据列表。

    Returns:
        可由附件服务保存和注入 workflow 的抽取结果。
    """

    text: str
    format: Literal["markdown", "text"]
    chars: int
    truncated: bool
    media: list[dict[str, Any]] = field(default_factory=list)


def extract_document(file_path: Path, settings: Settings | None = None, media_dir: Path | None = None) -> ExtractedDocument:
    """按文件扩展名抽取附件正文。

    Args:
        file_path: 待抽取的本地文件路径。
        settings: 可选配置;未传入时读取全局配置。
        media_dir: 可选媒体输出目录。

    Returns:
        结构化抽取结果。

    Raises:
        AttachmentExtractionError: 当文件类型不支持、内容为空或解析失败时抛出。
    """
    active_settings = settings or get_settings()
    suffix = file_path.suffix.lower()
    try:
        if suffix == ".txt":
            text = _read_text_file(file_path)
            return _build_result(text, "text", active_settings, [])
        if suffix == ".md":
            text = _read_text_file(file_path)
            return _build_result(text, "markdown", active_settings, [])
        if suffix == ".docx":
            text, media = convert_docx_to_markdown(file_path, media_dir=media_dir)
            return _build_result(text, "markdown", active_settings, media)
        if suffix == ".pptx":
            text, media = convert_pptx_to_markdown(file_path, media_dir=media_dir)
            return _build_result(text, "markdown", active_settings, media)
        if suffix == ".pdf":
            text = _extract_pdf_text(file_path)
            try:
                return _build_result(text, "text", active_settings, [])
            except AttachmentExtractionError as exc:
                raise AttachmentExtractionError("empty_extraction") from exc
        if suffix in {".doc", ".ppt"}:
            raise AttachmentExtractionError(f"不支持 {suffix} 旧版 Office 格式,请转换为 docx 或 pptx 后上传。")
        raise AttachmentExtractionError(f"不支持的附件类型: {suffix or 'unknown'}")
    except OfficeConversionError as exc:
        raise AttachmentExtractionError(str(exc)) from exc


def _read_text_file(file_path: Path) -> str:
    """读取文本文件,UTF-8 失败时使用容错解码。"""
    data = file_path.read_bytes()
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return data.decode("utf-8", errors="ignore")


def _extract_pdf_text(file_path: Path) -> str:
    """抽取 PDF 文本。

    Args:
        file_path: PDF 文件路径。

    Returns:
        合并后的页面文本。
    """
    try:
        from pypdf import PdfReader

        reader = PdfReader(str(file_path))
        return "\n\n".join(page.extract_text() or "" for page in reader.pages)
    except Exception as exc:
        raise AttachmentExtractionError("pdf_extract_failed") from exc


def _build_result(text: str, format_name: Literal["markdown", "text"], settings: Settings, media: list[dict[str, Any]]) -> ExtractedDocument:
    """归一化并按配置截断抽取文本。"""
    normalized = _normalize_text(text)
    if not normalized.strip():
        raise AttachmentExtractionError("附件抽取内容为空。")
    truncated = len(normalized) > settings.attachment_max_chars
    if truncated:
        normalized = normalized[: settings.attachment_max_chars]
    return ExtractedDocument(text=normalized, format=format_name, chars=len(normalized), truncated=truncated, media=media)


def _normalize_text(text: str) -> str:
    """执行轻量文本归一化。"""
    normalized = text.replace("\r\r\n", "\n").replace("\r\n", "\n").replace("\r", "\n")
    normalized = "".join(char for char in normalized if char == "\n" or char == "\t" or ord(char) >= 32)
    normalized = re.sub(r"[ \t]+", " ", normalized)
    normalized = re.sub(r"\n{3,}", "\n\n", normalized)
    return normalized.strip()


def _validate_url_for_fetch(url: str) -> None:
    """校验 URL 协议和解析地址,防止 SSRF。"""
    parsed = urlparse(url)
    if parsed.scheme != "https" or not parsed.hostname:
        raise AttachmentExtractionError("invalid_url")
    _validate_public_host(parsed.hostname)


def _validate_public_host(hostname: str) -> None:
    """校验主机名解析结果不属于内网或特殊地址。"""
    try:
        infos = socket.getaddrinfo(hostname, 443, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise AttachmentExtractionError("invalid_url") from exc
    for info in infos:
        address = info[4][0]
        ip = ipaddress.ip_address(address)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
            raise AttachmentExtractionError("ssrf_blocked")


def _download_url_to_temp(url: str, project_id: str) -> Path:
    """下载 URL 到系统临时目录并返回临时文件路径。"""
    req = request.Request(url, headers={"User-Agent": "pagent-file-extract/1.0"})
    with request.urlopen(req, timeout=_URL_TIMEOUT_SECONDS) as response:
        final_url = response.geturl() if hasattr(response, "geturl") else url
        _validate_url_for_fetch(final_url)
        content_type = str(response.headers.get("Content-Type", "")).split(";", 1)[0].strip().lower()
        if content_type not in _ALLOWED_URL_CONTENT_TYPES:
            raise AttachmentExtractionError("unsupported_content_type")
        content_length = response.headers.get("Content-Length")
        if content_length and int(content_length) > _MAX_URL_BYTES:
            raise AttachmentExtractionError("content_too_large")
        data = response.read(_MAX_URL_BYTES + 1)
    if len(data) > _MAX_URL_BYTES:
        raise AttachmentExtractionError("content_too_large")
    suffix = ".pdf" if content_type == "application/pdf" else ".txt"
    cache_name = hashlib.sha256(f"{project_id}:{url}".encode("utf-8")).hexdigest() + suffix
    path = Path(tempfile.gettempdir()) / f"pagent_file_extract_{cache_name}"
    path.write_bytes(data)
    return path


class FileExtractTool:
    """将附件抽取能力包装为工具。"""

    _url_cache: dict[tuple[str, str], ExtractedDocument] = {}

    def __init__(self, settings: Settings | None = None, project_id: str | None = None) -> None:
        """初始化文件抽取工具。

        Args:
            settings: 应用配置,未传入时读取全局配置。
            project_id: 当前案件 ID,用于隔离 URL 缓存。

        Returns:
            无返回值。
        """
        self.settings = settings or get_settings()
        self.project_id = re.sub(r"[^a-zA-Z0-9_-]", "_", (project_id or "default").strip()) or "default"

    def run(self, tool_input: dict) -> ToolObservation:
        """抽取本地文件或 HTTPS URL 正文。

        Args:
            tool_input: 包含 path 或 url 的输入。

        Returns:
            包含抽取文本的 observation;失败时返回稳定错误码。
        """
        url_value = str(tool_input.get("url") or "").strip()
        if url_value:
            return self._run_url(url_value)
        path_value = str(tool_input.get("path") or "").strip()
        if not path_value:
            return ToolObservation(tool_name="file_extract", error="invalid_input")
        try:
            document = extract_document(Path(path_value), self.settings)
        except AttachmentExtractionError as exc:
            return ToolObservation(tool_name="file_extract", error=str(exc) or "extract_failed")
        return self._document_observation(document, source_path=str(Path(path_value)))

    def _run_url(self, url: str) -> ToolObservation:
        """下载并抽取 HTTPS URL。"""
        if not self.settings.allow_network:
            return ToolObservation(tool_name="file_extract", error="network_disabled", external=True)
        cache_key = (self.project_id, hashlib.sha256(url.encode("utf-8")).hexdigest())
        if cache_key in self._url_cache:
            return self._document_observation(self._url_cache[cache_key], source_path="<cached>")
        try:
            _validate_url_for_fetch(url)
            downloaded_path = _download_url_to_temp(url, self.project_id)
            try:
                document = extract_document(downloaded_path, self.settings)
            finally:
                downloaded_path.unlink(missing_ok=True)
            self._url_cache[cache_key] = document
            return self._document_observation(document, source_path=str(downloaded_path))
        except AttachmentExtractionError as exc:
            return ToolObservation(tool_name="file_extract", error=str(exc), external=True)

    def _document_observation(self, document: ExtractedDocument, source_path: str) -> ToolObservation:
        """将抽取结果转换为工具 observation。"""
        return ToolObservation(
            tool_name="file_extract",
            evidence=[{"content": document.text, "format": document.format, "chars": document.chars, "truncated": document.truncated, "source_path": source_path}],
            sufficient=bool(document.text),
        )
