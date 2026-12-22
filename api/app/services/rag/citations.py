"""Resolve visible library references against one turn's numbered candidates."""

import re
from typing import Any

_FENCE = re.compile(r"^ {0,3}(```+|~~~+)(.*)")
_INLINE = re.compile(
    r"\\[\\\[]|"  # Escaped brackets
    r"(?<!`)(`++)(?!`).*?(?<!`)\1(?!`)|"  # Inline code
    r"!?\[[^\[\]\n]*\]\([^)\n]*\)",  # Markdown links and images
    re.DOTALL,
)
_MARKER = re.compile(r"\[([1-9][0-9]?)\](?!\()")
_DEFINITION = re.compile(r"(?m)^ {0,3}\[([^\[\]\n]{1,999})\]:[ \t]*\S+")
_LABEL = re.compile(r"\[([^\[\]\n]{1,999})\]")
_CLAUSE_BREAK = re.compile(r"[。！？!?，,；;\n]+")
_NO_ANSWER = re.compile(
    r"(?:因此|所以|但是?|不过|也)?"
    r"(?:(?:根据|在|从)?(?:提供的|现有|当前|给定的|所给|该|这份)?"
    r"(?:资料|文档|材料|原文|片段)(?:中|里|内)?(?:不足)?，?)?"
    r"(?:并未|未|没有|无法)(?:直接|明确|具体)?"
    r"(?:说明|提及|给出|找到|提供|回答|确定|判断|确认)[^。！？!?，,；;\n]*[。.!！]?"
)


def _prose(content: str) -> str:
    lines = []
    fence = ""
    for line in content.splitlines():
        match = _FENCE.match(line)
        if fence:
            if match and match[1].startswith(fence) and not match[2].strip():
                fence = ""
        elif match:
            fence = match[1]
        elif not line.startswith(("    ", "\t")):
            lines.append(line)
    # Inline code can itself be an answer, but its brackets are never references.
    return _INLINE.sub(lambda m: "code" if m[1] else " ", "\n".join(lines))


def _answer_indices(content: str) -> set[int]:
    statement = re.sub(r"[ \t*_]", "", _MARKER.sub("", content)).strip()
    if not re.search(r"\w", statement) or _NO_ANSWER.fullmatch(statement):
        return set()
    prose = _prose(content)
    # A pair like [1][2] denotes two sources unless [2] is a defined link label.
    links = {label.casefold() for label in _DEFINITION.findall(prose)}
    indices = set()
    cursor = 0
    declined = False
    for marker in _MARKER.finditer(prose):
        # Attach trailing markers to the preceding claim, including groups like 。[1][2].
        text = re.sub(r"[ \t*_]", "", prose[cursor : marker.start()])
        cursor = marker.end()
        for clause in reversed(_CLAUSE_BREAK.split(text)):
            if re.search(r"\w", clause):
                declined = bool(_NO_ANSWER.fullmatch(clause.lstrip("-#>")))
                break
        if declined:
            continue
        label = _LABEL.match(prose, marker.end())
        if marker[1] not in links and not (label and label[1].casefold() in links):
            indices.add(int(marker[1]))
    return indices


def answer_citations(content: str, candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep original indices, even when only a later candidate was cited."""
    if not candidates or all(item.get("is_question") for item in candidates):
        return candidates
    remaining = _answer_indices(content)
    result = []
    for item in candidates:
        index = item.get("index")
        if item.get("source_type") != "library_doc" or item.get("is_question"):
            # Direct question lists have their own numbering and feedback actions.
            result.append(item)
        elif isinstance(index, int) and index in remaining:
            remaining.remove(index)
            result.append(item)
    return result
