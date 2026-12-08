from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas.resume import TEMPLATE_IDS, ResumeContent, ResumeStyleConfig


def sample_resume() -> dict:
    return {
        "basics": {
            "name": "周行",
            "headline": "后端开发工程师 · 2027 届应届生",
            "phone": "138-0000-0000",
            "email": "zhouxing@example.com",
            "city": "上海",
            "links": [{"label": "GitHub", "url": "https://github.com/example"}],
            "avatar_url": None,
        },
        "section_order": ["education", "internships", "projects", "skills", "awards"],
        "education": [{
            "id": "edu_1",
            "school": "XX 大学",
            "degree": "本科 · 计算机科学与技术",
            "start_date": "2023.09",
            "end_date": "2027.06",
            "gpa": "3.82/4.0（前 10%）",
            "highlights": ["核心课程：操作系统、计算机网络、数据库系统"],
        }],
        "internships": [{
            "id": "int_1",
            "company": "星河科技",
            "role": "后端开发实习生",
            "start_date": "2026.06",
            "end_date": "2026.09",
            "city": "上海",
            "bullets": [{"id": "b_1", "text": "使用 Kafka 重构订单异步链路。"}],
        }],
        "projects": [{
            "id": "proj_1",
            "name": "库存扣减系统",
            "role": "核心开发者",
            "start_date": "2025.11",
            "end_date": "2026.03",
            "tech_stack": ["Go", "Redis"],
            "bullets": [{"id": "b_2", "text": "使用 Redis Lua 实现原子预扣减。"}],
        }],
        "skills": [{"id": "sk_1", "category": "编程语言", "items": "Go、Python"}],
        "awards": [{"id": "aw_1", "title": "区域赛银奖", "date": "2025.11", "detail": ""}],
    }


def test_resume_schema_accepts_document_05_example() -> None:
    content = ResumeContent.model_validate(sample_resume())

    assert content.basics.name == "周行"
    assert content.section_order == ["education", "internships", "projects", "skills", "awards"]
    assert content.projects[0].tech_stack == ["Go", "Redis"]


def test_resume_schema_rejects_unknown_nested_fields() -> None:
    invalid = sample_resume()
    invalid["basics"]["secret_note"] = "must not be silently stored"

    with pytest.raises(ValidationError):
        ResumeContent.model_validate(invalid)


def test_section_order_must_contain_each_section_once() -> None:
    invalid = sample_resume()
    invalid["section_order"] = ["education", "education"]

    with pytest.raises(ValidationError):
        ResumeContent.model_validate(invalid)


def test_resume_style_defaults_and_bounds() -> None:
    style = ResumeStyleConfig()

    assert style.font_family == "noto-sans"
    assert style.font_size_pt == 10.0
    assert style.line_height == 1.42
    assert style.page_margin_mm == 14
    assert style.accent_color == "#0F3D3E"
    assert style.smart_one_page is True
    with pytest.raises(ValidationError):
        ResumeStyleConfig(font_size_pt=5)


def test_template_allowlist_contains_exactly_six_templates() -> None:
    assert TEMPLATE_IDS == (
        "atelier-clean",
        "swiss-editorial",
        "pine-banner",
        "compact-tech",
        "executive-split",
        "academic-minimal",
    )
