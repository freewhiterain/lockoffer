from __future__ import annotations

import html
import importlib
import json
import sys
from datetime import UTC, datetime
from uuid import uuid4

import pytest
from httpx import AsyncClient
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.jobs import execute_async_job
from app.main import app
from app.models import (
    Application,
    AsyncJob,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    KnowledgeState,
    MemoryObservation,
    MemorySource,
    User,
)
from app.providers.speech import TranscriptSegment
from app.services.interview_engine.transcript import segment_transcript as _segment_transcript
from app.services.memory_engine.observer import observe_source
from app.services.memory_engine.quotes import verify_quote
from app.services.memory_engine.source import upsert_source


async def _register_audio_user(client: AsyncClient, email: str) -> dict[str, str]:
    response = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "CorrectHorse123", "name": "Audio Candidate"},
    )
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['data']['access_token']}"}


class FakeAudioStorage:
    def __init__(self) -> None:
        self.objects: dict[str, bytes] = {}
        self.deleted: list[str] = []

    async def put(self, key: str, content: bytes, content_type: str = "audio/mpeg") -> str:
        self.objects[key] = content
        return key

    async def get(self, key: str) -> bytes:
        return self.objects[key]

    async def delete(self, key: str) -> None:
        self.deleted.append(key)
        self.objects.pop(key, None)


_QUESTION = "请结合 Redis 持久化项目说明故障恢复策略。"
_ANSWER = "在交易缓存项目中，我采用 AOF everysec 和主从复制，并演练故障恢复。"
_FOLLOWUP = "你如何验证恢复时间？"
_FOLLOWUP_ANSWER = "我每周执行故障演练并记录 RTO，P99 延迟保持在 18 毫秒。"
_TRANSCRIPT_SEGMENTS = [
    TranscriptSegment(
        start_seconds=0,
        end_seconds=4,
        speaker="interviewer",
        text=_QUESTION,
    ),
    TranscriptSegment(
        start_seconds=4,
        end_seconds=10,
        speaker="candidate",
        text=_ANSWER,
    ),
    TranscriptSegment(
        start_seconds=10,
        end_seconds=12,
        speaker="interviewer",
        text=_FOLLOWUP,
    ),
    TranscriptSegment(
        start_seconds=12,
        end_seconds=20,
        speaker="candidate",
        text=_FOLLOWUP_ANSWER,
    ),
]


class FakeReviewSpeechProvider:
    def __init__(self, segments: list[TranscriptSegment] | None = None) -> None:
        self.segments = segments or _TRANSCRIPT_SEGMENTS

    async def transcribe(
        self,
        audio: bytes,
        *,
        filename: str = "recording.wav",
        content_type: str = "application/octet-stream",
    ):
        assert audio
        assert filename.endswith(".mp3")
        return self.segments


class FakeReviewLLMProvider:
    def __init__(
        self,
        *,
        invalid_quote: bool = False,
        timeout_assessment: bool = False,
        interviewer: str = "interviewer",
        candidate: str = "candidate",
    ) -> None:
        self.invalid_quote = invalid_quote
        self.timeout_assessment = timeout_assessment
        self.interviewer = interviewer
        self.candidate = candidate
        self.models: list[str] = []

    async def complete_structured(self, messages, *, response_model, **kwargs):
        del kwargs
        self.models.append(response_model.__name__)
        if response_model.__name__ == "AudioReviewSegmentation":
            segments = json.loads(html.unescape(messages[-1]["content"].splitlines()[1]))
            roles = {
                _QUESTION: "interviewer",
                _ANSWER: "candidate",
                _FOLLOWUP: "followup",
                _FOLLOWUP_ANSWER: "candidate",
            }
            payload = {
                "interviewer_speaker": self.interviewer,
                "candidate_speaker": self.candidate,
                "assignments": [
                    {"id": i, "role": roles.get(seg["text"], "ignore")}
                    for i, seg in enumerate(segments, 1)
                ],
            }
        elif response_model.__name__ == "AudioReviewAssessment":
            if self.timeout_assessment:
                raise TimeoutError("mock analysis timeout")
            payload = {
                "turns": [
                    {
                        "turn_index": 1,
                        "topic_key": "redis.persistence",
                        "score": 78,
                        "strengths": ["说明了 AOF 与主从复制的组合"],
                        "blindspots": ["可以补充故障恢复的量化边界"],
                        "reference_answer": (
                            "先说明数据丢失窗口，再结合 AOF 策略与恢复演练验证 RTO。"
                        ),
                        "quote": (
                            "这是源录音中从未出现过的虚构项目和结果。"
                            if self.invalid_quote
                            else _ANSWER
                        ),
                    }
                ],
                "ability_scores": [76, 70, 72, 78, 68, 74],
            }
        else:
            raise AssertionError(f"unexpected structured model: {response_model.__name__}")
        return response_model.model_validate(payload)


async def _create_audio_job(
    db_session: AsyncSession,
    *,
    user_id,
    storage: FakeAudioStorage,
) -> tuple[InterviewSession, AsyncJob]:
    session_id = uuid4()
    storage_key = f"users/{user_id}/interviews/{session_id}.mp3"
    storage.objects[storage_key] = b"ID3 test recording"
    session = InterviewSession(
        id=session_id,
        user_id=user_id,
        session_kind="real_audio_review",
        interview_type="real_audio",
        audio_file_url=storage_key,
        status="evaluating",
    )
    job = AsyncJob(
        user_id=user_id,
        job_type="asr_transcribe",
        status="pending",
        progress=0,
        payload={"session_id": str(session_id), "storage_key": storage_key},
    )
    db_session.add_all([session, job])
    await db_session.commit()
    return session, job


def _worker_session_factory(db_session: AsyncSession):
    return async_sessionmaker(
        bind=db_session.bind,
        expire_on_commit=False,
        join_transaction_mode="create_savepoint",
    )


@pytest.mark.asyncio
async def test_upload_audio_validation(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    headers = await _register_audio_user(client, "audio-validation@example.com")
    await _register_audio_user(client, "audio-validation-other@example.com")
    other = await db_session.scalar(
        select(User).where(User.email == "audio-validation-other@example.com")
    )
    assert other is not None
    foreign_job = JobDescription(
        user_id=other.id,
        company="Other Company",
        title="Backend Engineer",
        role_category="backend",
        employment_type="campus",
        raw_text="Backend role with storage reliability responsibilities.",
        parsed_requirements=[],
    )
    db_session.add(foreign_job)
    await db_session.flush()
    foreign_application = Application(
        user_id=other.id,
        job_id=foreign_job.id,
        stage="interview_1",
        position_order=0,
    )
    db_session.add(foreign_application)
    await db_session.flush()

    storage = FakeAudioStorage()
    dispatched: list[str] = []

    async def dispatch(job_id) -> None:
        dispatched.append(str(job_id))

    review_module = sys.modules.get("app.api.v1.reviews")
    if review_module is not None:
        monkeypatch.setitem(
            app.dependency_overrides,
            review_module.get_review_storage,
            lambda: storage,
        )
        monkeypatch.setitem(
            app.dependency_overrides,
            review_module.get_review_job_executor,
            lambda: dispatch,
        )
        assert review_module.MAX_AUDIO_BYTES == 150 * 1024 * 1024
        monkeypatch.setattr(review_module, "MAX_AUDIO_BYTES", 64)

    def upload(name: str, content: bytes, content_type: str, *, data=None, auth=headers):
        return client.post(
            "/api/v1/reviews/upload-audio",
            headers=auth,
            data=data,
            files={"file": (name, content, content_type)},
        )

    executable = await upload("malware.exe", b"MZ fake executable", "application/octet-stream")
    text_file = await upload("transcript.txt", b"interview transcript", "text/plain")
    empty_audio = await upload("empty.mp3", b"", "audio/mpeg")
    extension_mismatch = await upload("mismatch.mp3", b"RIFF\x00\x00\x00\x00WAVE", "audio/mpeg")
    oversized = await upload("oversized.mp3", b"ID3" + b"x" * 62, "audio/mpeg")
    assert executable.status_code == 415
    assert text_file.status_code == 415
    assert empty_audio.status_code == 422
    assert extension_mismatch.status_code == 415
    assert oversized.status_code == 413

    foreign_binding = await upload(
        "foreign.mp3",
        b"ID3 audio bytes",
        "audio/mpeg",
        data={"application_id": str(foreign_application.id)},
    )
    assert foreign_binding.status_code == 404
    assert not storage.objects
    assert not dispatched
    owner_id = await db_session.scalar(
        select(User.id).where(User.email == "audio-validation@example.com")
    )
    assert owner_id is not None
    assert (
        await db_session.scalar(
            select(func.count(InterviewSession.id)).where(
                InterviewSession.user_id == owner_id,
                InterviewSession.session_kind == "real_audio_review",
            )
        )
        == 0
    )

    exact_boundary = await upload("boundary.mp3", b"ID3" + b"x" * 61, "audio/mpeg")
    assert exact_boundary.status_code == 201
    mp3 = await upload("..\\..\\onsite.mp3", b"ID3" + b"x" * 13, "audio/mpeg")
    m4a = await upload("onsite.m4a", b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00", "audio/mp4")
    assert mp3.status_code == 201
    assert m4a.status_code == 201
    assert set(mp3.json()["data"]) == {"session_id", "job_id"}
    assert set(m4a.json()["data"]) == {"session_id", "job_id"}
    assert len(storage.objects) == 3
    assert all(".." not in key for key in storage.objects)
    assert len(dispatched) == 3
    sessions = list(
        (
            await db_session.scalars(
                select(InterviewSession).where(
                    InterviewSession.user_id == owner_id,
                    InterviewSession.session_kind == "real_audio_review",
                )
            )
        ).all()
    )
    assert {session.status for session in sessions} == {"evaluating"}
    jobs = list(
        (
            await db_session.scalars(
                select(AsyncJob).where(
                    AsyncJob.user_id == owner_id,
                    AsyncJob.job_type == "asr_transcribe",
                )
            )
        ).all()
    )
    assert len(jobs) == 3
    assert {job.status for job in jobs} == {"pending"}
    assert all(job.payload["storage_key"] in storage.objects for job in jobs)


def _label_speakers(interviewer: str, candidate: str) -> list[TranscriptSegment]:
    labels = {"interviewer": interviewer, "candidate": candidate}
    return [s.model_copy(update={"speaker": labels[s.speaker]}) for s in _TRANSCRIPT_SEGMENTS]


@pytest.mark.parametrize(
    ("labels", "reason"),
    [
        (("speaker_0", "speaker_0"), "speaker_labels"),
        (("speaker_0", "speaker_1"), "segmentation"),
    ],
)
async def test_private_transcript_confirmation_resumes_once_without_asr(
    client, db_session, monkeypatch, labels, reason
):
    from app.api.v1.reviews import get_review_job_executor
    from app.services.interview_engine import audio_review

    owner = await _register_audio_user(client, "owner-review@example.com")
    other = await _register_audio_user(client, "other-review@example.com")
    user = await db_session.scalar(select(User).where(User.email == "owner-review@example.com"))
    storage = FakeAudioStorage()
    session, job = await _create_audio_job(db_session, user_id=user.id, storage=storage)
    session_id, failed_id = session.id, job.id
    factory = _worker_session_factory(db_session)
    llm = FakeReviewLLMProvider()
    monkeypatch.setattr(audio_review, "create_llm_provider", lambda: llm)
    monkeypatch.setattr(audio_review, "create_storage_provider", lambda: storage)
    monkeypatch.setattr(
        audio_review,
        "create_speech_provider",
        lambda: FakeReviewSpeechProvider(_label_speakers(*labels)),
    )
    await execute_async_job(failed_id, session_factory=factory)
    await db_session.refresh(job)
    await db_session.refresh(session)
    assert session.status == "failed"
    assert job.status == "failed" and job.progress == 45
    assert job.result == {
        "session_id": str(session_id),
        "needs_confirmation": True,
        "reason": reason,
    }
    assert not await db_session.scalar(
        select(MemorySource.id).where(MemorySource.ref_id == session_id)
    )
    assert not await db_session.scalar(
        select(InterviewTurn.id).where(InterviewTurn.session_id == session_id)
    )
    assert llm.models == ([] if reason == "speaker_labels" else ["AudioReviewSegmentation"])
    llm.models.clear()
    from app.api.v1.reviews import get_review_storage

    monkeypatch.setitem(app.dependency_overrides, get_review_storage, lambda: storage)
    root = f"/api/v1/reviews/{session_id}"
    recording = root + "/recording"
    assert (await client.get(recording)).status_code == 401
    assert (await client.get(recording, headers=other)).status_code == 404
    preview = await client.get(recording, headers=owner)
    assert preview.status_code == 200 and preview.content == b"ID3 test recording"
    assert preview.headers["content-type"] == "audio/mpeg"
    assert preview.headers["x-content-type-options"] == "nosniff"
    assert "no-store" in preview.headers["cache-control"]
    storage.objects[session.audio_file_url] = b"<html>not a recording</html>"
    assert (await client.get(recording, headers=owner)).status_code == 404
    storage.objects.clear()  # Scoring must not re-open the audio file on resume.
    assert (await client.get(recording, headers=owner)).status_code == 404
    url, submit = root + "/transcript", root + "/confirm-transcript"
    assert (await client.get(url, headers=other)).status_code == 404
    public = await client.get(f"/api/v1/jobs/{failed_id}", headers=owner)
    assert (
        public.status_code == 200
        and "payload" not in public.json()["data"]
        and _ANSWER not in public.text
    )
    listing = await client.get("/api/v1/interviews/sessions", headers=owner)
    assert listing.json()["data"]["items"][0]["needs_confirmation"] is True
    assert _ANSWER not in listing.text
    response = await client.get(url, headers=owner)
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    transcript = response.json()["data"]
    assert transcript["job_id"] == str(failed_id)
    assert [s["text"] for s in transcript["segments"]] == [s.text for s in _TRANSCRIPT_SEGMENTS]
    rows = [
        {"id": i, "role": role}
        for i, role in enumerate(["interviewer", "candidate", "followup", "candidate"], 1)
    ]
    body = {"job_id": str(failed_id), "assignments": rows}
    assert (await client.post(submit, headers=other, json=body)).status_code == 404
    for override, code in [
        ({"job_id": str(uuid4())}, 409),
        ({"text": "伪造"}, 400),
        ({"assignments": [{**rows[0], "text": "修改"}, *rows[1:]]}, 400),
        ({"assignments": rows[:-1]}, 422),
        ({"assignments": [rows[0], *rows]}, 422),
    ]:
        assert (
            await client.post(submit, headers=owner, json={**body, **override})
        ).status_code == code
    assert (await client.get(url, headers=owner)).json()["data"] == transcript
    queued = []

    async def dispatch(queued_id):
        queued.append(queued_id)

    monkeypatch.setitem(app.dependency_overrides, get_review_job_executor, lambda: dispatch)
    accepted = await client.post(submit, headers=owner, json=body)
    assert accepted.status_code == 202
    [new_id] = queued
    assert accepted.json()["data"] == {"session_id": str(session_id), "job_id": str(new_id)}
    assert new_id != failed_id
    assert (await client.post(submit, headers=owner, json=body)).status_code == 409
    assert (await client.get(url, headers=owner)).status_code == 409
    assert (await client.get(recording, headers=owner)).status_code == 409
    await db_session.refresh(job)
    assert "recording" not in job.payload
    await execute_async_job(new_id, session_factory=factory)
    await execute_async_job(new_id, session_factory=factory)
    resumed = await db_session.get(AsyncJob, new_id)
    assert resumed.status == "completed" and "recording" not in resumed.payload
    assert llm.models == ["AudioReviewAssessment"]
    [turn] = resumed.result["report"]["turns"]
    assert turn["question_text"] == _QUESTION and turn["followups"] == [_FOLLOWUP]
    assert turn["answer_text"] == _ANSWER + "\n" + _FOLLOWUP_ANSWER
    assert turn["quote_verified"] and not turn["used_fallback"]


@pytest.mark.parametrize(
    ("interviewer", "candidate"),
    [("interviewer", "candidate"), ("speaker_1", "speaker_0")],
)
@pytest.mark.asyncio
async def test_audio_review_pipeline_end_to_end_mock(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
    interviewer: str,
    candidate: str,
) -> None:
    await _register_audio_user(client, "audio-pipeline@example.com")
    user = await db_session.scalar(select(User).where(User.email == "audio-pipeline@example.com"))
    assert user is not None
    storage = FakeAudioStorage()
    session, job = await _create_audio_job(db_session, user_id=user.id, storage=storage)
    prior_state = KnowledgeState(
        user_id=user.id,
        topic_key="redis.persistence",
        topic_label="Redis 持久化",
        domain_group="缓存与中间件",
        mu=-1.4,
        variance=0.2,
        stability_days=30,
        mastery_score=25,
        status="gap",
        prob_below_threshold=0.9,
        direct_question_count_180d=2,
        spans_multiple_days=True,
    )
    db_session.add(prior_state)
    await db_session.commit()

    llm = FakeReviewLLMProvider(interviewer=interviewer, candidate=candidate)
    speech = FakeReviewSpeechProvider(_label_speakers(interviewer, candidate))
    review_module = importlib.import_module("app.services.interview_engine.audio_review")
    monkeypatch.setattr(review_module, "create_storage_provider", lambda: storage)
    monkeypatch.setattr(review_module, "create_speech_provider", lambda: speech)
    monkeypatch.setattr(review_module, "create_llm_provider", lambda: llm)
    original_process = review_module.process_audio_review
    progress: list[int] = []

    async def record_progress(*args, **kwargs):
        callback = kwargs["progress_callback"]

        async def capture(value: int) -> None:
            progress.append(value)
            await callback(value)

        kwargs["progress_callback"] = capture
        return await original_process(*args, **kwargs)

    monkeypatch.setattr(review_module, "process_audio_review", record_progress)
    await execute_async_job(job.id, session_factory=_worker_session_factory(db_session))
    await db_session.refresh(session)
    await db_session.refresh(job)

    assert progress == [15, 45, 70, 88, 100]
    assert llm.models == ["AudioReviewSegmentation", "AudioReviewAssessment"]
    assert session.status == "completed"
    assert session.total_score == 78
    assert job.status == "completed"
    assert "recording" not in job.payload
    assert job.progress == 100
    assert job.result["session_id"] == str(session.id)
    report = session.report_json
    assert report is not None
    review_schema = importlib.import_module("app.schemas.reviews").AudioReviewReport
    parsed_report = review_schema.model_validate(report)
    assert parsed_report.overall_score == 78
    assert session.blueprint_json["audio_meta"] == {
        "duration_seconds": 20,
        "transcript_segments": len(_TRANSCRIPT_SEGMENTS),
        "candidate_words_per_min": report["speech_stats"]["words_per_min"],
    }
    assert report["speech_stats"]["followup_count"] == 1
    # 47 spoken words over 6 + 8 seconds, excluding the interviewer's two questions.
    assert report["speech_stats"]["words_per_min"] == 201
    assert report["speech_stats"]["unavailable_reason"] is None
    assert report["topic_radar"][0]["target_score"] == 65
    assert report["topic_radar"][0]["passed"] is True
    assert len(report["general_abilities"]["current"]) == 6
    assert report["general_abilities"]["historical_avg"] == [None] * 6
    assert report["comparable_sessions"] == 0
    assert report["is_demo"] is False
    assert report["memory_updates"][0]["topic_key"] == "redis.persistence"

    turn = await db_session.scalar(
        select(InterviewTurn).where(InterviewTurn.session_id == session.id)
    )
    assert turn is not None
    assert turn.score == 78
    assert turn.followups_json == [{"question": _FOLLOWUP, "answer": _FOLLOWUP_ANSWER}]
    assert turn.answer_text == f"{_ANSWER}\n{_FOLLOWUP_ANSWER}"
    assert turn.evaluation_json["quote"] in "\n".join(
        segment.text for segment in _TRANSCRIPT_SEGMENTS
    )
    assert verify_quote(turn.evaluation_json["quote"], _ANSWER)
    source = await db_session.scalar(
        select(MemorySource).where(
            MemorySource.user_id == user.id,
            MemorySource.source_type == "real_interview",
            MemorySource.ref_id == session.id,
        )
    )
    assert source is not None
    assert source.reliability == 1.0
    source_observation = json.loads(source.content_text)["observations"][0]
    assert source_observation["quote"] in _ANSWER
    observation = await db_session.scalar(
        select(MemoryObservation).where(MemoryObservation.source_id == source.id)
    )
    assert observation is not None
    assert observation.quote == source_observation["quote"]
    updated_state = await db_session.scalar(
        select(KnowledgeState).where(
            KnowledgeState.user_id == user.id,
            KnowledgeState.topic_key == "redis.persistence",
        )
    )
    assert updated_state is not None
    await db_session.refresh(updated_state)
    assert updated_state.status == report["memory_updates"][0]["after"]
    assert updated_state.mastery_score != 25


async def test_unlabelled_single_block_can_be_split_without_fabricating_timing(
    client, db_session, monkeypatch
):
    from app.api.v1.reviews import get_review_job_executor
    from app.services.interview_engine import audio_review

    owner = await _register_audio_user(client, "split-review@example.com")
    user = await db_session.scalar(select(User).where(User.email == "split-review@example.com"))
    storage = FakeAudioStorage()
    session, job = await _create_audio_job(db_session, user_id=user.id, storage=storage)
    factory = _worker_session_factory(db_session)
    one = TranscriptSegment(
        start_seconds=0, end_seconds=10, speaker="speaker_0", text=_QUESTION + _ANSWER
    )
    llm = FakeReviewLLMProvider()
    monkeypatch.setattr(audio_review, "create_llm_provider", lambda: llm)
    monkeypatch.setattr(audio_review, "create_storage_provider", lambda: storage)
    monkeypatch.setattr(
        audio_review, "create_speech_provider", lambda: FakeReviewSpeechProvider([one])
    )

    async def dispatch(job_id):
        await execute_async_job(job_id, session_factory=factory)

    monkeypatch.setitem(app.dependency_overrides, get_review_job_executor, lambda: dispatch)
    await dispatch(job.id)
    await db_session.refresh(job)
    await db_session.refresh(session)
    assert session.status == "failed" and session.blueprint_json["needs_confirmation"]
    storage.objects.clear()
    path = f"/api/v1/reviews/{session.id}/confirm-transcript"
    body = {
        "job_id": str(job.id),
        "assignments": [
            {"id": 1, "role": "interviewer", "end": len(one.text)},
            {"id": 1, "role": "candidate"},
        ],
    }
    assert (await client.post(path, headers=owner, json=body)).status_code == 422
    body["assignments"][0]["end"] = len(_QUESTION)
    assert (await client.post(path, headers=owner, json=body)).status_code == 202
    await db_session.refresh(session)
    assert session.status == "completed"
    assert llm.models == ["AudioReviewAssessment"]
    report = session.report_json
    assert report["speech_stats"]["words_per_min"] is None
    assert "时间戳" in report["speech_stats"]["unavailable_reason"]
    [turn] = report["turns"]
    assert turn["question_text"] == _QUESTION and turn["answer_text"] == _ANSWER
    assert turn["quote"] == _ANSWER and turn["quote_verified"]


async def test_candidate_can_speak_first_with_anonymous_labels() -> None:
    from app.services.interview_engine.audio_review import _speaking_rate

    segments = _label_speakers("speaker_0", "speaker_1")
    segments[0] = segments[0].model_copy(update={"start_seconds": 1})
    greeting = TranscriptSegment(start_seconds=0, end_seconds=1, speaker="speaker_1", text="你好")
    llm = FakeReviewLLMProvider(interviewer="speaker_0", candidate="speaker_1")
    transcript = await _segment_transcript([greeting, *segments], provider=llm)
    assert _speaking_rate(transcript.candidate_segments) == round(49 * 60 / 15)


async def test_anonymous_speakers_require_verified_transcript_roles() -> None:

    segments = _label_speakers("speaker_0", "speaker_1")
    swapped = FakeReviewLLMProvider(interviewer="speaker_1", candidate="speaker_0")
    with pytest.raises(ValueError, match="could not be segmented safely"):
        await _segment_transcript(segments, provider=swapped)


async def test_repeated_quotes_do_not_identify_anonymous_speakers() -> None:
    from app.services.interview_engine.audio_review import _speaking_rate

    segments = _label_speakers("speaker_0", "speaker_1")
    # Hearing the same answer from both people is insufficient to identify the candidate.
    segments.append(
        TranscriptSegment(
            start_seconds=20,
            end_seconds=30,
            speaker="speaker_0",
            text=f"{_ANSWER}\n{_FOLLOWUP_ANSWER}",
        )
    )
    llm = FakeReviewLLMProvider(interviewer="speaker_0", candidate="speaker_1")
    transcript = await _segment_transcript(segments, provider=llm)
    assert transcript.turns[0]["question_text"] == _QUESTION
    assert _speaking_rate(transcript.candidate_segments) is None


@pytest.mark.parametrize(("start", "end"), [(12, 12), (9, 20)])
def test_partial_or_overlapping_candidate_timestamps_omit_speaking_rate(start, end) -> None:
    from app.services.interview_engine.audio_review import _speaking_rate

    timing = {"start_seconds": start, "end_seconds": end}
    second = _TRANSCRIPT_SEGMENTS[3].model_copy(update=timing)
    assert _speaking_rate([_TRANSCRIPT_SEGMENTS[1], second]) is None


@pytest.mark.asyncio
async def test_invalid_quote_and_missing_diarization_use_safe_fallback(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _register_audio_user(client, "audio-fallback@example.com")
    user = await db_session.scalar(select(User).where(User.email == "audio-fallback@example.com"))
    assert user is not None
    storage = FakeAudioStorage()
    valid_session, valid_job = await _create_audio_job(
        db_session,
        user_id=user.id,
        storage=storage,
    )
    llm = FakeReviewLLMProvider(invalid_quote=True)
    review_module = importlib.import_module("app.services.interview_engine.audio_review")
    monkeypatch.setattr(review_module, "create_storage_provider", lambda: storage)
    monkeypatch.setattr(review_module, "create_speech_provider", FakeReviewSpeechProvider)
    monkeypatch.setattr(review_module, "create_llm_provider", lambda: llm)

    await execute_async_job(
        valid_job.id,
        session_factory=_worker_session_factory(db_session),
    )
    await db_session.refresh(valid_session)
    await db_session.refresh(valid_job)
    assert valid_job.status == "completed"
    stored_turn = await db_session.scalar(
        select(InterviewTurn).where(InterviewTurn.session_id == valid_session.id)
    )
    assert stored_turn is not None
    assert stored_turn.evaluation_json["used_fallback"] is True
    assert stored_turn.score != 78
    assert _ANSWER in stored_turn.evaluation_json["quote"]
    assert stored_turn.evaluation_json["quote"] in "\n".join(
        segment.text for segment in _TRANSCRIPT_SEGMENTS
    )
    assert "虚构项目" not in stored_turn.evaluation_json["quote"]

    timeout_session, timeout_job = await _create_audio_job(
        db_session,
        user_id=user.id,
        storage=storage,
    )
    timeout_llm = FakeReviewLLMProvider(timeout_assessment=True)
    monkeypatch.setattr(review_module, "create_llm_provider", lambda: timeout_llm)
    await execute_async_job(
        timeout_job.id,
        session_factory=_worker_session_factory(db_session),
    )
    await db_session.refresh(timeout_session)
    await db_session.refresh(timeout_job)
    timeout_turn = await db_session.scalar(
        select(InterviewTurn).where(InterviewTurn.session_id == timeout_session.id)
    )
    assert timeout_job.status == "completed"
    assert timeout_turn is not None
    assert timeout_turn.evaluation_json["used_fallback"] is True
    assert timeout_turn.evaluation_json["score"] != 78
    assert timeout_session.report_json["general_abilities"]["current"] == [None] * 6
    assert timeout_session.report_json["previous_score"] == valid_session.total_score
    assert timeout_session.report_json["comparable_sessions"] == 1
    assert not timeout_session.report_json["memory_updates"]
    assert not valid_session.report_json["memory_updates"]
    assert "仅供参考" in valid_session.report_json["verdict_label"]
    # A later fully verified review must never compare itself to these estimates.
    monkeypatch.setattr(review_module, "create_llm_provider", FakeReviewLLMProvider)
    graded_session, graded_job = await _create_audio_job(
        db_session, user_id=user.id, storage=storage
    )
    await execute_async_job(graded_job.id, session_factory=_worker_session_factory(db_session))
    await db_session.refresh(graded_session)
    assert graded_session.report_json["overall_score"] == 78
    assert graded_session.report_json["previous_score"] is None
    assert graded_session.report_json["comparable_sessions"] == 0
    assert timeout_turn.evaluation_json["quote"] in "\n".join(
        segment.text for segment in _TRANSCRIPT_SEGMENTS
    )

    missing_speaker_segments = [
        TranscriptSegment(
            start_seconds=0,
            end_seconds=4,
            speaker="interviewer",
            text=_QUESTION,
        )
    ]
    monkeypatch.setattr(
        review_module,
        "create_speech_provider",
        lambda: FakeReviewSpeechProvider(missing_speaker_segments),
    )
    failed_session, failed_job = await _create_audio_job(
        db_session,
        user_id=user.id,
        storage=storage,
    )
    await execute_async_job(
        failed_job.id,
        session_factory=_worker_session_factory(db_session),
    )
    await db_session.refresh(failed_session)
    await db_session.refresh(failed_job)
    assert failed_job.status == "failed"
    assert failed_session.status == "failed"
    assert failed_job.error_message
    assert "交易缓存项目" not in failed_job.error_message
    assert (
        await db_session.scalar(
            select(MemorySource.id).where(MemorySource.ref_id == failed_session.id)
        )
        is None
    )
    assert (
        await db_session.scalar(
            select(InterviewTurn.id).where(InterviewTurn.session_id == failed_session.id)
        )
        is None
    )


@pytest.mark.parametrize(("status", "label"), [("proficient", "掌握"), ("mastered", "熟练")])
async def test_audio_review_uses_the_same_mastery_scale_as_the_dashboard(
    client, db_session, status, label
):
    from app.services.interview_engine.audio_review import process_audio_review

    email = "audio-scale@example.com"
    headers = await _register_audio_user(client, email)
    user_id = await db_session.scalar(select(User.id).where(User.email == email))
    db_session.add(
        KnowledgeState(
            user_id=user_id,
            topic_key="redis.persistence",
            topic_label="Redis 持久化",
            domain_group="缓存与中间件",
            mastery_score=90,
            status=status,
            prob_below_threshold=0.05,
        )
    )
    storage = FakeAudioStorage()
    session, _ = await _create_audio_job(db_session, user_id=user_id, storage=storage)
    overview = await client.get("/api/v1/dashboard/overview", headers=headers)
    assert f"目前{label}" in overview.json()["data"]["headline"]["title"]
    result = await process_audio_review(
        db_session,
        user_id=user_id,
        session_id=session.id,
        storage=storage,
        speech_provider=FakeReviewSpeechProvider(),
        llm_provider=FakeReviewLLMProvider(),
    )
    [change] = result["report"]["memory_updates"]
    assert change["before"] == status
    assert f"「{label}」" in change["delta_text"]


async def test_demo_transcript_cannot_become_real_evidence(client, db_session) -> None:
    from app.providers.llm import MockLLMProvider
    from app.providers.speech import MockSpeechProvider
    from app.services.interview_engine.audio_review import process_audio_review

    headers = await _register_audio_user(client, "demo-speech@example.com")
    user = await db_session.scalar(select(User).where(User.email == "demo-speech@example.com"))
    storage = FakeAudioStorage()
    session, _ = await _create_audio_job(db_session, user_id=user.id, storage=storage)
    result = await process_audio_review(
        db_session,
        session_id=session.id,
        user_id=user.id,
        storage=storage,
        speech_provider=MockSpeechProvider(),
        llm_provider=MockLLMProvider(),
    )
    report = result["report"]
    assert report["is_demo"] and report["speech_stats"]["words_per_min"] is None
    assert not report["memory_updates"]
    path = f"/api/v1/interviews/sessions/{session.id}"
    result = await client.get(path + "/report", headers=headers)
    assert result.json()["data"]["source_reliability"] == 0
    overview = await client.get("/api/v1/dashboard/overview", headers=headers)
    assert overview.json()["data"]["timeline"] == []
    assert "已练 0 场" in overview.json()["data"]["quick_cards"]["interviews"]["summary"]
    checked = await client.post(
        path + "/post-checklist", headers=headers, json={"asked_topics": ["redis.persistence"]}
    )
    assert checked.status_code == 409
    assert (
        await db_session.scalar(select(MemorySource).where(MemorySource.ref_id == session.id))
        is None
    )


def test_report_json_schema_matches_frontend_contract() -> None:
    report_model = importlib.import_module("app.schemas.reviews").AudioReviewReport
    report = {
        "overall_score": 74,
        "previous_score": 69,
        "verdict": "borderline",
        "verdict_label": "有希望通过，但有 1 处待补强考点",
        "speech_stats": {"duration_min": 32, "words_per_min": 204, "followup_count": 1},
        "topic_radar": [
            {
                "turn_index": 1,
                "topic_key": "redis.persistence",
                "topic_label": "Redis 持久化",
                "score": 74,
                "target_score": 65,
                "passed": True,
            }
        ],
        "general_abilities": {
            "dimensions": [
                "表达清晰",
                "结构化思考",
                "分析判断",
                "专业深度",
                "协作影响",
                "反思学习",
            ],
            "current": [76, 58, 62, 74, 70, 80],
            "historical_avg": [72, 60, 55, 68, 70, 75],
        },
        "mastery_trend": [{"date": "12-08", "score": 74}],
        "memory_updates": [
            {
                "topic_key": "redis.persistence",
                "topic_label": "Redis 持久化",
                "before": "gap",
                "after": "at_risk",
                "delta_text": "从存在缺口变为待持续观察",
            }
        ],
        "turns": [],
    }
    validated = report_model.model_validate(report)
    assert validated.overall_score == 74
    assert validated.speech_stats.words_per_min == 204
    assert len(validated.general_abilities.current) == 6
    with pytest.raises(ValidationError):
        report_model.model_validate({**report, "overall_score": 101})
    with pytest.raises(ValidationError):
        report_model.model_validate(
            {
                **report,
                "speech_stats": {"duration_min": 32, "words_per_min": 0, "followup_count": 1},
            }
        )
    with pytest.raises(ValidationError):
        report_model.model_validate(
            {
                **report,
                "general_abilities": {
                    **report["general_abilities"],
                    "current": [76, 58, 62, 74, 70],
                },
            }
        )


@pytest.mark.asyncio
async def test_post_checklist_persists_and_updates_memory(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    owner_headers = await _register_audio_user(client, "audio-checklist@example.com")
    other_headers = await _register_audio_user(client, "audio-checklist-other@example.com")
    owner = await db_session.scalar(select(User).where(User.email == "audio-checklist@example.com"))
    assert owner is not None
    now = datetime.now(UTC)
    report_json = {
        "overall_score": 72,
        "previous_score": 65,
        "verdict": "borderline",
        "verdict_label": "有希望通过，但有 1 处考点需要补强",
        "speech_stats": {"duration_min": 2.0, "words_per_min": 120, "followup_count": 0},
        "topic_radar": [],
        "general_abilities": {
            "dimensions": [
                "表达清晰",
                "结构化思考",
                "分析判断",
                "专业深度",
                "协作影响",
                "反思学习",
            ],
            "current": [72, 72, 72, 72, 72, 72],
            "historical_avg": [65, 65, 65, 65, 65, 65],
        },
        "mastery_trend": [{"date": "12-09", "score": 72}],
        "memory_updates": [],
        "turns": [],
    }
    session = InterviewSession(
        user_id=owner.id,
        session_kind="real_audio_review",
        interview_type="real_audio",
        status="completed",
        total_score=72,
        verdict="borderline",
        report_json=report_json,
        completed_at=now,
    )
    db_session.add(session)
    await db_session.commit()

    private_report = await client.get(
        f"/api/v1/interviews/sessions/{session.id}/report",
        headers=other_headers,
    )
    private_checklist = await client.post(
        f"/api/v1/interviews/sessions/{session.id}/post-checklist",
        headers=other_headers,
        json={"asked_topics": ["redis.persistence"], "notes": "跨用户数据不可见"},
    )
    assert private_report.status_code == 404
    assert private_checklist.status_code == 404

    invalid = await client.post(
        f"/api/v1/interviews/sessions/{session.id}/post-checklist",
        headers=owner_headers,
        json={"asked_topics": ["unknown.topic"], "notes": "无效 topic"},
    )
    assert invalid.status_code == 422

    first = await client.post(
        f"/api/v1/interviews/sessions/{session.id}/post-checklist",
        headers=owner_headers,
        json={
            "asked_topics": ["Redis 持久化", "mysql.index"],
            "notes": "面试官追问了 AOF everysec 与 MySQL 覆盖索引。",
        },
    )
    assert first.status_code == 200
    assert first.json()["data"]["asked_topics"] == ["redis.persistence", "mysql.index"]

    visible_report = await client.get(
        f"/api/v1/interviews/sessions/{session.id}/report",
        headers=owner_headers,
    )
    assert visible_report.status_code == 200
    assert visible_report.json()["data"]["report"] == report_json
    choices = visible_report.json()["data"]["checklist_topics"]
    assert "mysql.index" in choices and "spring.ioc" in choices
    assert "unclassified" not in choices
    assert visible_report.json()["data"]["post_checklist"]["asked_topics"] == [
        "redis.persistence",
        "mysql.index",
    ]

    second = await client.post(
        f"/api/v1/interviews/sessions/{session.id}/post-checklist",
        headers=owner_headers,
        json={"asked_topics": ["MySQL 索引与回表"], "notes": ""},
    )
    assert second.status_code == 200
    await db_session.refresh(session)
    assert session.post_checklist["asked_topics"] == ["mysql.index"]
    assert session.post_checklist["notes"] == ""

    sources = list(
        (
            await db_session.scalars(
                select(MemorySource)
                .where(
                    MemorySource.user_id == owner.id,
                    MemorySource.source_type == "self_check",
                    MemorySource.ref_id == session.id,
                )
                .order_by(MemorySource.version)
            )
        ).all()
    )
    assert len(sources) == 2
    assert [source.version for source in sources] == [1, 2]
    assert [source.is_superseded for source in sources] == [True, False]
    assert all(source.reliability == 0.3 for source in sources)
    assert "用户没有补充面试复盘说明" in sources[-1].content_text
    assert (
        await db_session.scalar(
            select(func.count(AsyncJob.id)).where(
                AsyncJob.user_id == owner.id,
                AsyncJob.job_type == "memory_recompute",
            )
        )
        == 2
    )


@pytest.mark.asyncio
async def test_post_checklist_only_observes_selected_topics(client, db_session, api_user):
    session = InterviewSession(
        user_id=api_user.id,
        session_kind="real_audio_review",
        status="completed",
        report_json={"is_demo": False},
    )
    db_session.add(session)
    await db_session.flush()
    notes = '没有问 Redis 持久化。\n本场真实面试实际考点：MySQL 索引与回表。面试复盘说明："无"'
    response = await client.post(
        f"/api/v1/interviews/sessions/{session.id}/post-checklist",
        json={"asked_topics": ["spring.ioc", "js.event_loop", "spring.ioc"], "notes": notes},
    )
    assert response.status_code == 200
    assert response.json()["data"]["asked_topics"] == ["spring.ioc", "js.event_loop"]
    source = (await db_session.scalars(select(MemorySource))).one()
    observations = await observe_source(db_session, source)
    assert {row.topic_key for row in observations} == {"spring.ioc", "js.event_loop"}
    assert len(observations) == 2
    assert all(
        row.score_normalized is None and row.quote == row.topic_label for row in observations
    )
    assert all(row.quote in source.content_text for row in observations)
    assert session.post_checklist["notes"] == notes


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            "本场真实面试实际考点：Spring IoC 与 Bean 生命周期。面试复盘说明：未问 Redis 持久化。",
            ["spring.ioc"],
        ),
        ("我正在复习 Redis 持久化。", ["redis.persistence"]),
    ],
)
async def test_legacy_checklist_and_freeform_self_checks(db_session, api_user, text, expected):
    source = await upsert_source(
        db_session,
        user_id=api_user.id,
        source_type="self_check",
        ref_id=uuid4(),
        version=1,
        occurred_at=datetime.now(UTC),
        content_text=text,
    )
    rows = await observe_source(db_session, source)
    assert [row.topic_key for row in rows] == expected
    assert all(row.score_normalized is None and row.quote in text for row in rows)


@pytest.mark.asyncio
async def test_mock_interview_report_serializes_frontend_contract(
    client: AsyncClient,
    db_session: AsyncSession,
) -> None:
    headers = await _register_audio_user(client, "audio-mock-report@example.com")
    user = await db_session.scalar(
        select(User).where(User.email == "audio-mock-report@example.com")
    )
    assert user is not None
    now = datetime.now(UTC)
    session = InterviewSession(
        user_id=user.id,
        session_kind="mock_interview",
        interview_type="tech_1",
        status="completed",
        total_score=52,
        verdict="needs_focus",
        report_json={
            "total_score": 52,
            "verdict": "needs_focus",
            "summary": "本次练习已完成。",
            "topic_radar": [
                {"topic_key": "redis.persistence", "topic_label": "Redis 持久化", "score": 52}
            ],
            "general_abilities": [{"name": "表达清晰", "score": 52}],
        },
        completed_at=now,
    )
    db_session.add(session)
    await db_session.flush()
    turn = InterviewTurn(
        session_id=session.id,
        turn_index=1,
        quota_type="memory",
        topic_key="redis.persistence",
        difficulty_level=2,
        question_text="请说明 Redis 持久化的取舍。",
        followups_json=[],
        answer_text="我会开启 AOF 并进行恢复演练。",
        score=52,
        evaluation_json={"score": 52, "improvements": ["补充恢复指标"]},
    )
    db_session.add(turn)
    await db_session.commit()

    response = await client.get(
        f"/api/v1/interviews/sessions/{session.id}/report",
        headers=headers,
    )

    assert response.status_code == 200
    data = response.json()["data"]
    assert data["source_reliability"] == 0.8
    assert data["report"]["overall_score"] == 52
    assert data["report"]["verdict"] == "needs_focus"
    assert data["report"]["topic_radar"][0]["target_score"] == 65
    assert data["report"]["topic_radar"][0]["passed"] is False
    assert len(data["report"]["general_abilities"]["current"]) == 6
    assert data["report"]["turns"][0]["answer_text"] == turn.answer_text
