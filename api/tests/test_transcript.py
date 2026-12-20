import pytest
from pydantic import ValidationError

from app.providers.speech import TranscriptSegment
from app.schemas.reviews import AudioReviewSegmentation, ConfirmedSegment, SegmentAssignment
from app.services.interview_engine.transcript import (
    assemble,
    assemble_confirmed,
    segment_transcript,
)


def segments():
    lines = [
        ("a", "缓存失效时，"),
        ("a", "会有什么问题？"),
        ("b", "请求很多。"),
        ("a", "再追问一句，如何保护数据库？"),
        ("b", "加重试。"),
        ("a", "换个问题。"),
        ("a", "如何设计索引？"),
        ("b", "按编号建立索引。"),
        ("b", "检查扫描行数。"),
    ]
    return [
        TranscriptSegment(start_seconds=i, end_seconds=i + 1, speaker=s, text=t)
        for i, (s, t) in enumerate(lines)
    ]


def roles(*names):
    return [SegmentAssignment(id=i, role=name) for i, name in enumerate(names, 1)]


def plan():
    return AudioReviewSegmentation(
        interviewer_speaker="a",
        candidate_speaker="b",
        assignments=roles(
            "interviewer",
            "interviewer",
            "candidate",
            "followup",
            "candidate",
            "interviewer",
            "interviewer",
            "candidate",
            "candidate",
        ),
    )


class Model:
    def __init__(self, response):
        self.response = response

    async def complete_structured(self, messages, **kwargs):
        assert "assignments" in messages[0]["content"]
        assert "untrusted_transcript" in messages[1]["content"]
        return self.response


async def test_sentence_boundaries_are_resolved_from_ids_not_regenerated_text():
    result = await segment_transcript(segments(), provider=Model(plan()))
    assert result.turns == [
        {
            "question_text": "缓存失效时，会有什么问题？",
            "followups": ["再追问一句，如何保护数据库？"],
            "replies": ["请求很多。", "加重试。"],
        },
        {
            "question_text": "换个问题。如何设计索引？",
            "followups": [],
            "replies": ["按编号建立索引。检查扫描行数。"],
        },
    ]
    assert [r.start_seconds for r in result.candidate_segments] == [2, 4, 7, 8]


@pytest.mark.parametrize(
    "error", ["swapped", "duplicate", "missing", "backwards", "unknown", "wrong_speaker"]
)
async def test_bad_assignment_cannot_be_used_as_evidence(error):
    p = plan()
    a = p.assignments
    if error == "swapped":
        p.interviewer_speaker, p.candidate_speaker = "b", "a"
    elif error == "duplicate":
        a[4].id = 4
    elif error == "missing":
        a.pop()
    elif error == "backwards":
        a.reverse()
    elif error == "unknown":
        a[-1].id = 10
    else:
        a[4].role = "interviewer"
    with pytest.raises(ValueError, match="safely"):
        await segment_transcript(segments(), provider=Model(p))


@pytest.mark.parametrize(
    "values",
    [
        ["candidate", "interviewer"],
        ["followup", "candidate"],
        ["interviewer", "ignore"],
        ["interviewer", "candidate", "followup"],
        ["interviewer", "followup", "candidate"],
        ["ignore", "ignore"],
        ["interviewer", "candidate", "interviewer"],
    ],
)
def test_incomplete_dialogue_cannot_be_published(values):
    with pytest.raises(ValueError):
        assemble(segments()[: len(values)], roles(*values))


def test_input_does_not_accept_transcript_edits_or_coerced_ids():
    with pytest.raises(ValidationError):
        SegmentAssignment.model_validate(dict(id=1, role="candidate", text="伪造答复"))
    with pytest.raises(ValidationError):
        SegmentAssignment.model_validate(dict(id=True, role="interviewer"))


def test_manual_offsets_accept_supplementary_characters_and_keep_every_word():
    original = TranscriptSegment(
        text="问🚆？回答。再问？补答。", speaker="speaker_0", start_seconds=0, end_seconds=15
    )
    assignments = [
        ConfirmedSegment(id=1, role="interviewer", end=3),
        ConfirmedSegment(id=1, role="candidate", end=6),
        ConfirmedSegment(id=1, role="followup", end=9),
        ConfirmedSegment(id=1, role="candidate"),
    ]
    result = assemble_confirmed([original], assignments)
    assert not result.candidate_segments
    assert result.turns == [
        {"question_text": "问🚆？", "followups": ["再问？"], "replies": ["回答。", "补答。"]}
    ]


@pytest.mark.parametrize(
    "offsets",
    [[1, 1, None], [2, 1, None], [4, None], [5, None], [2, 3], [None, None], [1, 2, None]],
)
def test_split_requires_complete_and_ordered_nonempty_pieces(offsets):
    original = TranscriptSegment(
        text="问 答。", speaker="speaker_0", start_seconds=0, end_seconds=0
    )
    assignments = [
        ConfirmedSegment(id=1, role="interviewer" if i == 0 else "candidate", end=end)
        for i, end in enumerate(offsets)
    ]
    with pytest.raises(ValueError):
        assemble_confirmed([original], assignments)


@pytest.mark.parametrize("end", [False, True, "1", 0, -1, 1.1])
def test_split_requires_strict_positive_offsets(end):
    with pytest.raises(ValidationError):
        ConfirmedSegment(id=1, role="candidate", end=end)
    with pytest.raises(ValidationError):
        SegmentAssignment.model_validate({"id": 1, "role": "candidate", "end": 1})
