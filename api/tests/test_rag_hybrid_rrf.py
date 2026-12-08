from io import BytesIO

import pymupdf
import pytest
from docx import Document

from app.services.rag.chunker import (
    MAX_DOCUMENT_BYTES,
    DocumentParseError,
    chunk_document,
)


def test_markdown_structure_aware_chunking() -> None:
    long_paragraph = " ".join(
        "Kafka 幂等键能够让消费者在重复投递时识别同一业务事件。" for _ in range(36)
    )
    markdown = (
        "# 消息系统\n\n"
        "## Kafka 幂等\n\n"
        f"{long_paragraph}\n\n"
        "### Offset 提交\n\n"
        "提交 offset 之前先完成业务写入，避免消息丢失。"
    )

    chunks = chunk_document("面经.md", markdown.encode("utf-8"))

    assert len(chunks) >= 3
    assert [chunk.chunk_index for chunk in chunks] == list(range(len(chunks)))
    assert all(len(chunk.content) <= 650 for chunk in chunks)
    kafka_chunks = [chunk for chunk in chunks if chunk.heading_path == "消息系统 > Kafka 幂等"]
    assert len(kafka_chunks) >= 2
    assert kafka_chunks[0].content[-80:] in kafka_chunks[1].content
    assert any(chunk.heading_path == "消息系统 > Kafka 幂等 > Offset 提交" for chunk in chunks)


def test_document_parser_supports_pdf_docx_and_utf8_text() -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "PostgreSQL vector search supports semantic retrieval.")
    pdf_bytes = pdf.tobytes()
    pdf.close()

    word = Document()
    word.add_heading("Kafka Architecture", level=1)
    word.add_paragraph("The consumer commits its offset after the database transaction.")
    docx_buffer = BytesIO()
    word.save(docx_buffer)

    pdf_chunks = chunk_document("architecture.pdf", pdf_bytes)
    docx_chunks = chunk_document("architecture.docx", docx_buffer.getvalue())
    text_chunks = chunk_document("notes.txt", "幂等键保证重复消息只生效一次。".encode())

    assert "PostgreSQL vector search" in pdf_chunks[0].content
    assert docx_chunks[0].heading_path == "Kafka Architecture"
    assert "commits its offset" in docx_chunks[0].content
    assert "幂等键" in text_chunks[0].content


def test_document_parser_rejects_unsupported_empty_and_oversized_files() -> None:
    with pytest.raises(DocumentParseError, match="仅支持"):
        chunk_document("payload.exe", b"not a document")
    with pytest.raises(DocumentParseError, match="为空"):
        chunk_document("empty.md", b"  \n")
    with pytest.raises(DocumentParseError, match="20 MiB"):
        chunk_document("large.txt", b"x" * (MAX_DOCUMENT_BYTES + 1))
