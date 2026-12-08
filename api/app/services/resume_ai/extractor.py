from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Mapping

from app.core.config import get_settings
from app.providers.llm import LLMProvider, create_llm_provider
from app.schemas.resume import ResumeContent
from app.services.resume_ai.guards import build_resume_import_messages

_HEADING_MAP: Mapping[str, str] = {
    "教育经历": "education",
    "教育背景": "education",
    "学历教育": "education",
    "实习经历": "internships",
    "工作经历": "internships",
    "工作经验": "internships",
    "项目经历": "projects",
    "项目经验": "projects",
    "专业技能": "skills",
    "技能特长": "skills",
    "技能清单": "skills",
    "荣誉奖项": "awards",
    "奖项荣誉": "awards",
    "获奖经历": "awards",
}
_DATE_RE = re.compile(r"(?:19|20)\d{2}[./年-](?:0?[1-9]|1[0-2])")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d -]{7,15}\d)(?!\d)")


def _clean_line(value: str) -> str:
    return value.strip().lstrip("#*-•· ").strip()


def _make_bullets(lines: list[str], prefix: str) -> list[dict[str, str]]:
    return [
        {"id": f"{prefix}-{index}", "text": line}
        for index, line in enumerate(lines, 1)
        if line
    ]


def structure_resume_text(raw_text: str) -> ResumeContent:
    """Conservative offline extraction used for mock mode; preserve unsupported text for review."""
    sections: dict[str, list[str]] = defaultdict(list)
    basics_lines: list[str] = []
    current: str | None = None
    for raw_line in raw_text.splitlines():
        line = _clean_line(raw_line)
        if not line:
            continue
        heading = line.rstrip(":： ").lower()
        matched = next((key for key in _HEADING_MAP if key in heading), None)
        if matched:
            current = _HEADING_MAP[matched]
            continue
        if current:
            sections[current].append(line)
        else:
            basics_lines.append(line)

    basics: dict[str, object] = {"links": [], "avatar_url": None}
    if basics_lines:
        first_line = basics_lines[0]
        if not _EMAIL_RE.search(first_line) and not first_line.startswith(("求职意向", "应聘岗位")):
            basics["name"] = first_line[:80]
    for line in basics_lines:
        if line.startswith(("求职意向", "应聘岗位", "求职方向")):
            basics["headline"] = line.split("：", 1)[-1].split(":", 1)[-1][:160]
        email = _EMAIL_RE.search(line)
        phone = _PHONE_RE.search(line)
        if email:
            basics["email"] = email.group(0)
        if phone:
            basics["phone"] = phone.group(0)

    education: list[dict[str, object]] = []
    if lines := sections["education"]:
        first = lines[0]
        pieces = [part.strip() for part in re.split(r"[|｜]", first)]
        dates = _DATE_RE.findall(first)
        education.append(
            {
                "id": "import-education-1",
                "school": pieces[0][:240],
                "degree": pieces[1][:240] if len(pieces) > 1 else "",
                "start_date": dates[0] if dates else "",
                "end_date": dates[1] if len(dates) > 1 else "",
                "gpa": "",
                "highlights": [*pieces[2:], *lines[1:]][:12],
            }
        )

    experiences: dict[str, list[dict[str, object]]] = {}
    for section, entry_prefix, label_keys in (
        ("internships", "import-internship", ("company", "role")),
        ("projects", "import-project", ("name", "role")),
    ):
        lines = sections[section]
        entries: list[dict[str, object]] = []
        if lines:
            pieces = [part.strip() for part in re.split(r"[|｜]", lines[0])]
            dates = _DATE_RE.findall(lines[0])
            entry: dict[str, object] = {
                "id": f"{entry_prefix}-1",
                label_keys[0]: pieces[0][:240],
                label_keys[1]: pieces[1][:240] if len(pieces) > 1 else "",
                "start_date": dates[0] if dates else "",
                "end_date": dates[1] if len(dates) > 1 else "",
                "bullets": _make_bullets(lines[1:], f"{entry_prefix}-bullet"),
            }
            if section == "internships":
                entry["city"] = ""
            else:
                entry["tech_stack"] = []
            entries.append(entry)
        experiences[section] = entries

    skills = [
        {"id": f"import-skill-{index}", "category": "技能", "items": line[:1000]}
        for index, line in enumerate(sections["skills"], 1)
    ]
    awards = [
        {"id": f"import-award-{index}", "title": line[:240], "date": "", "detail": ""}
        for index, line in enumerate(sections["awards"], 1)
    ]

    recognized = set(_HEADING_MAP.values())
    has_known_sections = any(sections[key] for key in recognized)
    if not has_known_sections and basics_lines:
        preserved_lines = basics_lines[1:] if len(basics_lines) > 1 else basics_lines
        experiences["projects"] = [
            {
                "id": "import-unclassified-1",
                "name": "导入原文（待整理）",
                "role": "",
                "start_date": "",
                "end_date": "",
                "tech_stack": [],
                "bullets": _make_bullets(preserved_lines, "import-unclassified-bullet"),
            }
        ]

    payload = {
        "basics": basics,
        "education": education,
        "internships": experiences.get("internships", []),
        "projects": experiences.get("projects", []),
        "skills": skills,
        "awards": awards,
    }
    return ResumeContent.model_validate(payload)


async def extract_resume_content(
    raw_text: str,
    *,
    provider: LLMProvider | None = None,
) -> ResumeContent:
    settings = get_settings()
    if settings.llm_provider == "mock" and provider is None:
        return structure_resume_text(raw_text)
    model_provider = provider or create_llm_provider(settings)
    messages = build_resume_import_messages(raw_text)
    return await model_provider.complete_structured(
        messages,
        response_model=ResumeContent,
        model=settings.llm_model_fast,
        temperature=0.0,
    )
