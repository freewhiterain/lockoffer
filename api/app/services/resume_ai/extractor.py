from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Iterator, Mapping
from dataclasses import dataclass

from pydantic import ValidationError

from app.core.config import get_settings
from app.providers.llm import LLMProvider, create_llm_provider
from app.schemas.resume import ResumeContent
from app.services.resume_ai.guards import build_resume_import_messages
from app.services.resume_ai.parser import ResumeDocumentError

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
_DATE_RE = re.compile(r"(?:19|20)\d{2}[./年-](?:1[0-2]|0?[1-9])(?!\d)月?|至今")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+?\d[\d -]{7,15}\d)(?!\d)")
_CITY_RE = re.compile(r"(?:所在城市|现居地?|当前城市|城市)\s*[:：]\s*([^|｜,，;；]+)")
_HEADLINE_RE = re.compile(r"(?:求职意向|应聘岗位|求职方向)\s*[:：]\s*([^|｜]+)")
_BULLET_RE = re.compile(r"^(?:[-*+]\s+|[•·]|\d+[.)、]\s+)")
_SECTION_FIELDS = {"education": "school", "internships": "company", "projects": "name"}


@dataclass(frozen=True, slots=True)
class _Line:
    number: int
    text: str
    level: int
    bullet: bool
    first: bool

    @property
    def explicit(self) -> bool:
        return not self.bullet and bool(self.level or "|" in self.text or "｜" in self.text)


def _outline(raw_text: str) -> dict[str, list[_Line]]:
    sections: dict[str, list[_Line]] = defaultdict(list)
    current, first = "basics", True
    for number, raw in enumerate(raw_text.splitlines(), 1):
        value = raw.strip()
        level = len(value) - len(value.lstrip("#"))
        value = value[level:].strip()
        bullet = _BULLET_RE.match(value)
        text = value[bullet.end() :].strip() if bullet else value
        if text.startswith("**") and text.endswith("**"):
            text = text[2:-2].strip()
        if not text:
            continue
        section = _HEADING_MAP.get(text.rstrip(":： "))
        if section and not bullet:
            current, first = section, True
            continue
        sections[current].append(_Line(number, text, level, bool(bullet), first))
        first = False
    return sections


def _groups(lines: list[_Line]) -> Iterator[list[_Line]]:
    group: list[_Line] = []
    for line in lines:
        # Nested headings such as "#### 工作成果" belong to the current entry.
        level = group[0].level if group else 0
        new_entry = line.explicit and (not level or 0 < line.level <= level)
        if group and (line.first or new_entry):
            yield group
            group = []
        group.append(line)
    if group:
        yield group


def _bullets(lines: list[_Line]) -> list[dict[str, str]]:
    return [{"id": f"import-bullet-L{line.number}", "text": line.text} for line in lines]


def _entries(section: str, lines: list[_Line]) -> list[dict[str, object]]:
    entries = []
    for group in _groups(lines):
        header, *details = group
        pieces = [item.strip() for item in re.split(r"[|｜]", header.text) if item.strip()]
        if header.bullet or not pieces:
            pieces, details = ["导入原文（待确认）"], group
        dates = _DATE_RE.findall(header.text) if not header.bullet else []
        labels = [p for p in pieces[1:] if not _DATE_RE.match(p)]
        entry: dict[str, object] = {
            "id": f"import-{section}-L{header.number}",
            _SECTION_FIELDS[section]: pieces[0],
            "start_date": dates[0] if dates else "",
            "end_date": dates[1] if len(dates) > 1 else "",
        }
        if section == "education":
            entry["degree"] = " · ".join(labels)
            entry["highlights"] = [line.text for line in details]
        else:
            if section == "internships":
                entry["city"] = next((m[1].strip() for p in labels if (m := _CITY_RE.match(p))), "")
                labels = [p for p in labels if not _CITY_RE.match(p)]
            entry["role"] = " · ".join(labels)
            entry["bullets"] = _bullets(details)
        entries.append(entry)
    return entries


def _basics(lines: list[_Line]) -> dict[str, str]:
    fields = {}
    for idx, line in enumerate(lines):
        value = line.text
        if city := _CITY_RE.search(value):
            fields["city"] = city[1].strip()
        if headline := _HEADLINE_RE.search(value):
            fields["headline"] = headline[1].strip()
        if email := _EMAIL_RE.search(value):
            fields["email"] = email[0]
        if phone := _PHONE_RE.search(value):
            fields["phone"] = phone[0]
        candidate = re.split(r"[|｜]", value)[0].strip()
        if idx == 0 and not (":" in candidate or "：" in candidate or "@" in candidate):
            fields["name"] = candidate[:80]
        if name := re.match(r"姓名\s*[:：]\s*(.+)", candidate):
            fields["name"] = name[1][:80]
    return fields


def structure_resume_text(raw_text: str) -> ResumeContent:
    """Use explicit section boundaries and preserve original line numbers in imported IDs."""
    sections = _outline(raw_text)
    basics = sections["basics"]
    payload: dict[str, object] = {
        "basics": _basics(basics),
        **{key: _entries(key, sections[key]) for key in _SECTION_FIELDS},
        "skills": [
            {"id": f"import-skill-L{line.number}", "category": "技能", "items": line.text}
            for line in sections["skills"]
        ],
        "awards": [
            {"id": f"import-award-L{line.number}", "title": line.text}
            for line in sections["awards"]
        ],
    }
    if basics and not any(sections[key] for key in _HEADING_MAP.values()):
        payload["projects"] = [
            {
                "id": "import-unclassified-1",
                "name": "导入原文（待整理）",
                "bullets": _bullets(basics[1:] or basics),
            }
        ]
    return _validate_import(payload)


def _validate_import(payload: dict[str, object]) -> ResumeContent:
    try:
        return ResumeContent.model_validate(payload)
    except ValidationError as error:
        raise ResumeDocumentError("简历字段或经历条目超出限制，请精简或分段后导入") from error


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
    result = await model_provider.complete_structured(
        messages,
        response_model=ResumeContent,
        model=settings.llm_model_fast,
        temperature=0.0,
    )
    # Preserve explicit source boundaries even when a provider merges several entries.
    sections = _outline(raw_text)
    payload = result.model_dump(mode="json")
    for key, title in _SECTION_FIELDS.items():
        lines = sections[key]
        if not lines or not all(group[0].explicit for group in _groups(lines)):
            continue
        entries = _entries(key, lines)
        # Optional provider metadata must be grounded in this specific source block.
        for entry, inferred, group in zip(entries, payload[key], _groups(lines), strict=False):
            if entry[title] != inferred[title]:
                continue
            evidence = "\n".join(line.text for line in group)
            for field in ("gpa", "city", "degree", "role", "start_date", "end_date"):
                value = inferred.get(field)
                if value and not entry.get(field) and value in evidence:
                    entry[field] = value
            if key == "projects":
                entry["tech_stack"] = [t for t in inferred["tech_stack"] if t in evidence]
        payload[key] = entries
    if city := _basics(sections["basics"]).get("city"):
        payload["basics"]["city"] = city
    return _validate_import(payload)
