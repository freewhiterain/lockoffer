from __future__ import annotations

import re
from dataclasses import dataclass
from io import BytesIO
from pathlib import Path

import pymupdf
from docx import Document
from docx.table import Table
from docx.text.paragraph import Paragraph

MAX_DOCUMENT_BYTES = 20 * 1024 * 1024
DEFAULT_CHUNK_CHARS = 600
DEFAULT_OVERLAP_CHARS = 80
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".md", ".markdown", ".txt"}


class DocumentParseError(ValueError):
    """A library upload cannot be decoded into useful text."""


@dataclass(frozen=True, slots=True)
class DocumentChunk:
    chunk_index: int
    heading_path: str | None
    content: str


@dataclass(frozen=True, slots=True)
class _TextBlock:
    heading_path: str | None
    content: str


def _normalize_text(value: str) -> str:
    lines = [line.replace("\x00", "").strip() for line in value.replace("\r\n", "\n").split("\n")]
    compact: list[str] = []
    for line in lines:
        if line or (compact and compact[-1]):
            compact.append(line)
    return "\n".join(compact).strip()


def _markdown_blocks(value: str) -> list[_TextBlock]:
    blocks: list[_TextBlock] = []
    headings: list[tuple[int, str]] = []
    paragraph: list[str] = []

    def flush() -> None:
        content = _normalize_text("\n".join(paragraph))
        if content:
            blocks.append(
                _TextBlock(
                    " > ".join(title for _, title in headings) or None,
                    content,
                )
            )
        paragraph.clear()

    for line in value.replace("\r\n", "\n").split("\n"):
        match = re.match(r"^(#{1,6})\s+(.+?)\s*#*\s*$", line)
        if match:
            flush()
            level = len(match.group(1))
            headings = [(depth, title) for depth, title in headings if depth < level]
            headings.append((level, match.group(2).strip()))
        elif line.strip():
            paragraph.append(line.strip())
        else:
            flush()
    flush()
    return blocks


def _docx_blocks(content: bytes) -> list[_TextBlock]:
    try:
        document = Document(BytesIO(content))
    except Exception as error:
        raise DocumentParseError("无法读取 Word 文档，请检查文件是否损坏") from error

    blocks: list[_TextBlock] = []
    headings: list[tuple[int, str]] = []
    for item in document.iter_inner_content():
        if isinstance(item, Paragraph):
            text = _normalize_text(item.text)
            if not text:
                continue
            match = re.fullmatch(r"Heading\s+(\d+)", item.style.name, re.IGNORECASE)
            if match:
                level = int(match.group(1))
                headings = [(depth, title) for depth, title in headings if depth < level]
                headings.append((level, text))
                continue
            blocks.append(
                _TextBlock(" > ".join(title for _, title in headings) or None, text)
            )
        elif isinstance(item, Table):
            for row in item.rows:
                values = [cell.text.strip().replace("\n", " / ") for cell in row.cells]
                line = " | ".join(value for value in values if value)
                if line:
                    blocks.append(
                        _TextBlock(" > ".join(title for _, title in headings) or None, line)
                    )
    return blocks


def _pdf_blocks(content: bytes) -> list[_TextBlock]:
    try:
        document = pymupdf.open(stream=content, filetype="pdf")
    except (pymupdf.FileDataError, ValueError) as error:
        raise DocumentParseError("无法读取 PDF，请检查文件是否损坏") from error
    try:
        blocks = [
            _normalize_text(block[4])
            for page in document
            for block in page.get_text("blocks", sort=True)
            if len(block) > 4 and isinstance(block[4], str) and block[4].strip()
        ]
    finally:
        document.close()
    return [_TextBlock(None, block) for block in blocks if block]


def _plain_text_blocks(content: bytes) -> list[_TextBlock]:
    try:
        value = content.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise DocumentParseError("文本文件必须使用 UTF-8 编码") from error
    return [_TextBlock(None, part) for part in re.split(r"\n\s*\n", _normalize_text(value)) if part]


def _document_blocks(filename: str, content: bytes) -> list[_TextBlock]:
    extension = Path(filename).suffix.lower()
    if extension not in SUPPORTED_EXTENSIONS:
        raise DocumentParseError("仅支持 PDF、DOCX、Markdown 或 TXT 文件")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise DocumentParseError("资料文件不能超过 20 MiB")
    if not content or not content.strip():
        raise DocumentParseError("资料文件为空，请选择包含文字的文件")

    if extension == ".pdf":
        blocks = _pdf_blocks(content)
    elif extension == ".docx":
        blocks = _docx_blocks(content)
    elif extension in {".md", ".markdown"}:
        try:
            text = content.decode("utf-8-sig")
        except UnicodeDecodeError as error:
            raise DocumentParseError("Markdown 文件必须使用 UTF-8 编码") from error
        blocks = _markdown_blocks(text)
    else:
        blocks = _plain_text_blocks(content)

    if not any(block.content.strip() for block in blocks):
        raise DocumentParseError("没有从资料中提取到可用文字")
    return blocks


def _preferred_break(value: str, max_chars: int) -> int:
    limit = min(max_chars, len(value))
    floor = int(max_chars * 0.55)
    candidates: list[int] = []
    paragraph_break = value.rfind("\n\n", 0, limit + 1)
    if paragraph_break >= floor:
        candidates.append(paragraph_break)
    for punctuation in "。！？；.!?;\n":
        position = value.rfind(punctuation, 0, limit + 1)
        if position >= floor:
            candidates.append(position + 1)
    whitespace = max(value.rfind(" ", 0, limit + 1), value.rfind("\n", 0, limit + 1))
    if whitespace >= floor:
        candidates.append(whitespace)
    return max(candidates) if candidates else limit


def _split_section(value: str, max_chars: int, overlap_chars: int) -> list[str]:
    remaining = _normalize_text(value)
    chunks: list[str] = []
    while len(remaining) > max_chars:
        end = _preferred_break(remaining, max_chars)
        piece = remaining[:end].rstrip()
        if not piece:
            piece = remaining[:max_chars]
            end = len(piece)
        chunks.append(piece)
        tail = piece[-overlap_chars:] if overlap_chars else ""
        remaining = tail + remaining[end:].lstrip()
    if remaining:
        chunks.append(remaining)
    return chunks


def chunk_document(
    filename: str,
    content: bytes,
    *,
    max_chars: int = DEFAULT_CHUNK_CHARS,
    overlap_chars: int = DEFAULT_OVERLAP_CHARS,
) -> list[DocumentChunk]:
    """Parse an allowed document and split it at structure-aware boundaries."""
    if max_chars < 1 or overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("chunk size must be positive and overlap smaller than chunk size")

    sections: list[tuple[str | None, list[str]]] = []
    for block in _document_blocks(filename, content):
        if sections and sections[-1][0] == block.heading_path:
            sections[-1][1].append(block.content)
        else:
            sections.append((block.heading_path, [block.content]))

    chunks: list[DocumentChunk] = []
    for heading_path, paragraphs in sections:
        section_text = "\n\n".join(paragraphs)
        for part in _split_section(section_text, max_chars, overlap_chars):
            if part.strip():
                chunks.append(
                    DocumentChunk(
                        chunk_index=len(chunks),
                        heading_path=heading_path,
                        content=part,
                    )
                )
    return chunks
