"""Keep unfinished editing prompts out of submitted documents, including old drafts."""

import re
from unicodedata import normalize

_EDIT_MARKER = re.compile(
    r"[\[【({<「](?:请核实|请补充|请填写|待补充|待填写|待核实|待确认|TODO\b|TBD\b)"
    r"|请核实(?:并)?补充[:：]"
    r"|^(?:待核实|待补充|待填写|待确认|请核实补充)$",
    re.IGNORECASE,
)


def has_edit_marker(text: str) -> bool:
    """Match explicit prompts, not ordinary references to verification or technical brackets."""
    compact = re.sub(r"[\s\u200b\ufeff]", "", normalize("NFKC", text))
    return bool(_EDIT_MARKER.search(compact))


_SECTIONS = {
    "basics": "基本信息",
    "education": "教育经历",
    "internships": "实习经历",
    "projects": "项目经历",
    "skills": "专业技能",
    "awards": "荣誉奖项",
}
_FIELDS = {
    "name": "名称",
    "headline": "求职意向",
    "phone": "电话",
    "email": "邮箱",
    "city": "城市",
    "label": "链接名称",
    "url": "链接地址",
    "school": "学校",
    "degree": "学历",
    "start_date": "开始日期",
    "end_date": "结束日期",
    "gpa": "成绩",
    "company": "公司",
    "role": "职位",
    "category": "技能类别",
    "items": "技能内容",
    "title": "奖项名称",
    "date": "日期",
    "detail": "奖项描述",
}
_REPEATED = {
    "links": "条链接",
    "bullets": "条描述",
    "highlights": "条亮点",
    "tech_stack": "项技术",
}


def export_issues(content: dict) -> list[dict[str, str]]:
    """Return only schema paths and display labels. Never echo private resume values."""
    issues = []

    def visit(value: object, path: str, label: str) -> None:
        if isinstance(value, str) and has_edit_marker(value):
            issues.append(
                {
                    "path": path,
                    "label": label,
                    "message": "请填写已核实的内容，或删除这处编辑提示。",
                }
            )
        elif isinstance(value, dict):
            for field, item in value.items():
                if field in _FIELDS:
                    visit(item, f"{path}.{field}", f"{label} · {_FIELDS[field]}")
                elif field in _REPEATED or field == "text":
                    visit(item, f"{path}.{field}", label)
        elif isinstance(value, list):
            unit = _REPEATED.get(path.rsplit(".", 1)[-1], "项")
            for index, item in enumerate(value):
                visit(item, f"{path}.{index}", f"{label} · 第 {index + 1} {unit}")

    for section, title in _SECTIONS.items():
        visit(content.get(section), section, title)
    return issues
