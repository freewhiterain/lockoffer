from __future__ import annotations

from io import BytesIO
from pathlib import Path

import pymupdf
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

MAX_RESUME_FILE_BYTES = 10 * 1024 * 1024
SUPPORTED_RESUME_EXTENSIONS = {".pdf", ".docx", ".md", ".txt"}


class ResumeDocumentError(ValueError):
    def __init__(self, message: str, *, status_code: int = 422, code: int = 42201) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _normalize_text(value: str) -> str:
    lines = [line.replace("\x00", "").strip() for line in value.replace("\r\n", "\n").split("\n")]
    compact: list[str] = []
    for line in lines:
        if line or (compact and compact[-1]):
            compact.append(line)
    return "\n".join(compact).strip()


def _parse_pdf(content: bytes) -> str:
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except (pymupdf.FileDataError, ValueError) as error:
        raise ResumeDocumentError("无法读取 PDF，请检查文件是否损坏") from error
    try:
        blocks = [
            block[4].strip()
            for page in document
            for block in page.get_text("blocks", sort=True)
            if len(block) > 4 and isinstance(block[4], str) and block[4].strip()
        ]
    finally:
        document.close()
    text = _normalize_text("\n".join(blocks))
    if len(text) < 50:
        raise ResumeDocumentError("暂不支持纯图片扫描版 PDF，请上传文字版 PDF 或 Word")
    return text


def _parse_docx(content: bytes) -> str:
    try:
        document = Document(BytesIO(content))
    except Exception as error:
        raise ResumeDocumentError("无法读取 Word 文档，请检查文件是否损坏") from error
    blocks: list[str] = []
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            if item.text.strip():
                blocks.append(item.text)
        elif isinstance(item, Table):
            for row in item.rows:
                values = [cell.text.strip().replace("\n", " / ") for cell in row.cells]
                line = " | ".join(value for value in values if value)
                if line:
                    blocks.append(line)
    text = _normalize_text("\n".join(blocks))
    if not text:
        raise ResumeDocumentError("没有从 Word 文档中提取到可用文字")
    return text


def parse_resume_document(filename: str, content: bytes) -> str:
    if len(content) > MAX_RESUME_FILE_BYTES:
        raise ResumeDocumentError("简历文件不能超过 10MB", status_code=413, code=41301)
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_RESUME_EXTENSIONS:
        raise ResumeDocumentError(
            "仅支持 PDF、DOCX、Markdown 或 TXT 文件", status_code=415, code=41501
        )
    if not content:
        raise ResumeDocumentError("简历文件为空，请选择有效文件")
    if extension == ".pdf":
        return _parse_pdf(content)
    if extension == ".docx":
        return _parse_docx(content)
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ResumeDocumentError("文本文件必须使用 UTF-8 编码") from error
    # Keep line numbers stable for structured text imports, including blank lines.
    text = text.replace("\x00", "").replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        raise ResumeDocumentError("没有从文件中提取到可用文字")
    return text
