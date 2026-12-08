from __future__ import annotations

import importlib
import json
import sys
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
from app.services.memory_engine.quotes import verify_quote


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

    async def transcribe(self, audio: bytes, *, filename: str = "recording.wav"):
        assert audio
        assert filename.endswith(".mp3")
        return self.segments

    async def synthesize(self, text: str) -> bytes:
        return text.encode()


class FakeReviewLLMProvider:
    def __init__(
        self,
        *,
        invalid_quote: bool = False,
        timeout_assessment: bool = False,
    ) -> None:
        self.invalid_quote = invalid_quote
        self.timeout_assessment = timeout_assessment
        self.models: list[str] = []

    async def complete_structured(self, messages, *, response_model, **kwargs):
        del messages, kwargs
        self.models.append(response_model.__name__)
        if response_model.__name__ == "AudioReviewSegmentation":
            payload = {
                "interviewer_speaker": "interviewer",
                "candidate_speaker": "candidate",
                "turns": [
                    {
                        "question_text": _QUESTION,
                        "followups": [_FOLLOWUP],
                        "answer_text": f"{_ANSWER}\n{_FOLLOWUP_ANSWER}",
                    }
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
    extension_mismatch = await upload(
        "mismatch.mp3", b"RIFF\x00\x00\x00\x00WAVE", "audio/mpeg"
    )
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
    owner_id = (await db_session.scalar(
        select(User.id).where(User.email == "audio-validation@example.com")
    ))
    assert owner_id is not None
    assert await db_session.scalar(
        select(func.count(InterviewSession.id)).where(
            InterviewSession.user_id == owner_id,
            InterviewSession.session_kind == "real_audio_review",
        )
    ) == 0

    exact_boundary = await upload("boundary.mp3", b"ID3" + b"x" * 61, "audio/mpeg")
    assert exact_boundary.status_code == 201
    mp3 = await upload("..\\..\\onsite.mp3", b"ID3" + b"x" * 13, "audio/mpeg")
    m4a = await upload(
        "onsite.m4a", b"\x00\x00\x00\x18ftypM4A \x00\x00\x00\x00", "audio/mp4"
    )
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


@pytest.mark.asyncio
async def test_audio_review_pipeline_end_to_end_mock(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _register_audio_user(client, "audio-pipeline@example.com")
    user = await db_session.scalar(
        select(User).where(User.email == "audio-pipeline@example.com")
    )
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

    llm = FakeReviewLLMProvider()
    speech = FakeReviewSpeechProvider()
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
    assert job.progress == 100
    assert job.result["session_id"] == str(session.id)
    report = session.report_json
    assert report is not None
    review_schema = importlib.import_module("app.schemas.reviews").AudioReviewReport
    parsed_report = review_schema.model_validate(report)
    assert parsed_report.overall_score == 78
    assert report["speech_stats"]["followup_count"] == 1
    assert report["topic_radar"][0]["target_score"] == 65
    assert report["topic_radar"][0]["passed"] is True
    assert len(report["general_abilities"]["current"]) == 6
    assert report["memory_updates"][0]["topic_key"] == "redis.persistence"

    turn = await db_session.scalar(
        select(InterviewTurn).where(InterviewTurn.session_id == session.id)
    )
    assert turn is not None
    assert turn.score == 78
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


@pytest.mark.asyncio
async def test_invalid_quote_and_missing_diarization_use_safe_fallback(
    client: AsyncClient,
    db_session: AsyncSession,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    await _register_audio_user(client, "audio-fallback@example.com")
    user = await db_session.scalar(
        select(User).where(User.email == "audio-fallback@example.com")
    )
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
    assert await db_session.scalar(
        select(MemorySource.id).where(MemorySource.ref_id == failed_session.id)
    ) is None
    assert await db_session.scalar(
        select(InterviewTurn.id).where(InterviewTurn.session_id == failed_session.id)
    ) is None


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
