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


async def _resume_auth_headers(client) -> dict[str, str]:
    from uuid import uuid4

    response = await client.post(
        "/api/v1/auth/register",
        json={
            "email": f"resume-ai-{uuid4().hex}@example.com",
            "password": "ValidPass123",
            "name": "周行",
        },
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


@pytest.mark.asyncio
async def test_import_markdown_creates_structured_resume(client) -> None:
    headers = await _resume_auth_headers(client)
    markdown = """# 周行
求职意向：后端开发

## 教育经历
星海大学 | 计算机科学与技术 | 本科 | 2023.09 - 2027.06

## 实习经历
星河科技 | 后端开发实习生
- 使用 Kafka 重构订单异步链路。

## 项目经历
分布式库存系统 | 核心开发者
- 使用 Redis Lua 实现原子预扣减。

## 专业技能
Go、Python、Redis
"""
    response = await client.post(
        "/api/v1/resumes/import",
        headers=headers,
        files={"file": ("zhou.md", markdown.encode(), "text/markdown")},
    )

    assert response.status_code == 201, response.text
    content = response.json()["data"]["content_json"]
    assert content["basics"]["name"] == "周行"
    assert content["internships"][0]["bullets"][0]["text"] == "使用 Kafka 重构订单异步链路。"
    assert content["projects"][0]["bullets"][0]["text"] == "使用 Redis Lua 实现原子预扣减。"


@pytest.mark.asyncio
async def test_import_empty_scanned_pdf_returns_422(client) -> None:
    headers = await _resume_auth_headers(client)
    document = pymupdf.open()
    document.new_page()
    pdf_bytes = document.tobytes()
    document.close()

    response = await client.post(
        "/api/v1/resumes/import",
        headers=headers,
        files={"file": ("scanned.pdf", pdf_bytes, "application/pdf")},
    )

    assert response.status_code == 422
    assert response.json()["code"] == 42201
