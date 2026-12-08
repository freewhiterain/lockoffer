from io import BytesIO

import pymupdf
import pytest
from docx import Document

from app.services.resume_ai.parser import ResumeDocumentError, parse_resume_document


def test_parse_markdown_and_docx_resume() -> None:
    markdown = "# 周行\n\n## 项目经历\n- 使用 Redis Lua 实现原子预扣减。"
    extracted_markdown = parse_resume_document("resume.md", markdown.encode())
    assert "使用 Redis Lua 实现原子预扣减。" in extracted_markdown

    document = Document()
    document.add_paragraph("周行")
    document.add_paragraph("项目经历")
    table = document.add_table(rows=1, cols=2)
    table.cell(0, 0).text = "星河科技"
    table.cell(0, 1).text = "后端实习生"
    buffer = BytesIO()
    document.save(buffer)
    extracted = parse_resume_document("resume.docx", buffer.getvalue())
    assert "星河科技" in extracted and "后端实习生" in extracted


def test_parse_empty_scanned_pdf_returns_422() -> None:
    document = pymupdf.open()
    document.new_page()
    buffer = document.tobytes()
    document.close()

    with pytest.raises(ResumeDocumentError) as error:
        parse_resume_document("scanned.pdf", buffer)

    assert error.value.status_code == 422
    assert error.value.code == 42201
    assert "扫描版 PDF" in str(error.value)
