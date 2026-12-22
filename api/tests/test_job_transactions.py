"""Worker invariants across independent PostgreSQL transactions."""

import asyncio
import subprocess
import sys
from datetime import UTC, datetime
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import delete, func, select, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core import jobs
from app.core.job_recovery import recover_jobs
from app.models import (
    AsyncJob,
    InterviewSession,
    InterviewTurn,
    KnowledgeState,
    MemoryObservation,
    MemorySource,
    User,
)
from app.providers.speech import TranscriptSegment
from app.schemas.reviews import AudioReviewAssessment, AudioReviewSegmentation
from app.services.memory_engine.review_queue import build_review_queue
from app.services.memory_engine.source import upsert_source


async def test_committing_workers_use_their_own_tables_even_after_migrations(test_engine):
    async with test_engine.connect() as db:
        # A migration may already have installed all application tables in public.
        for name in ("users", "async_jobs", "question_reviews", "memory_sources"):
            schema = await db.scalar(
                text(
                    "SELECT n.nspname FROM pg_class c JOIN pg_namespace n "
                    "ON n.oid = c.relnamespace WHERE c.oid = to_regclass(:name)"
                ),
                {"name": name},
            )
            assert schema == await db.scalar(select(func.current_schema()))
            assert schema != "public"


@pytest.fixture
async def pending(test_engine):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with factory.begin() as db:
        user = User(email="worker@example.test", name="Worker", password_hash="unused")
        db.add(user)
        await db.flush()
        source = await upsert_source(
            db,
            user_id=user.id,
            source_type="mock_interview",
            ref_id=uuid4(),
            version=1,
            occurred_at=datetime.now(UTC),
            content_text=(
                '{"observations":[{"topic_key":"redis.persistence",'
                '"observation_type":"answer_eval","score_normalized":0.4,'
                '"quote":"我选择使用 AOF 写入策略"}]}'
            ),
        )
        job = AsyncJob(user_id=user.id, job_type="memory_recompute", status="pending")
        db.add(job)
    return factory, job, source


async def test_recovery_skips_active_worker_and_resumes_cancelled_one(pending, monkeypatch):
    factory, job, _ = pending
    execute = jobs._run_job
    ready = asyncio.Event()
    attempts = []

    async def pause(db, row, report):
        attempts.append(row.id)
        result = await execute(db, row, report)
        if len(attempts) == 1:
            ready.set()
            await asyncio.Event().wait()
        return result

    monkeypatch.setattr(jobs, "_run_job", pause)
    async with asyncio.timeout(10), asyncio.TaskGroup() as group:
        original = group.create_task(jobs.execute_async_job(job.id, session_factory=factory))
        await ready.wait()
        await recover_jobs(factory)
        assert attempts == [job.id]
        original.cancel()
    await asyncio.gather(recover_jobs(factory), recover_jobs(factory))
    assert attempts == [job.id, job.id]
    async with factory() as reader:
        assert (await reader.get(AsyncJob, job.id)).status == "completed"
        assert await reader.scalar(select(func.count()).select_from(MemoryObservation)) == 1


async def test_recovery_passes_a_slow_job_even_across_a_page_boundary(pending, monkeypatch):
    factory, job, _ = pending
    async with factory.begin() as db:
        db.add_all(
            AsyncJob(user_id=job.user_id, job_type="memory_recompute", status="pending")
            for _ in range(64)
        )
        ids = (await db.scalars(select(AsyncJob.id).order_by(AsyncJob.id))).all()
    blocked = asyncio.Event()
    last = asyncio.Event()
    release = asyncio.Event()
    seen = []

    async def process(db, row, report):
        seen.append(row.id)
        if row.id == ids[0]:
            blocked.set()
            await release.wait()
        elif row.id == ids[-1]:
            last.set()
        return {}

    monkeypatch.setattr(jobs, "_run_job", process)
    recovery = asyncio.create_task(recover_jobs(factory))
    try:
        await asyncio.wait_for(blocked.wait(), 3)
        await asyncio.wait_for(last.wait(), 5)
    finally:
        release.set()
        await recovery
    assert sorted(seen) == ids


async def test_recovery_and_dispatch_share_capacity_before_opening_sessions(pending, monkeypatch):
    factory, job, _ = pending
    async with factory.begin() as db:
        rows = [
            AsyncJob(user_id=job.user_id, job_type="memory_recompute", status="pending")
            for _ in range(3)
        ]
        db.add_all(rows)
    release = asyncio.Event()
    full = asyncio.Event()
    reached = []

    async def process(db, row, report):
        reached.append(row.id)
        if len(reached) == 4:
            full.set()
        await release.wait()
        return {}

    monkeypatch.setattr(jobs, "_run_job", process)
    opened = []

    def tracked_factory():
        opened.append(True)
        return factory()

    async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
        tasks.create_task(recover_jobs(factory))
        await full.wait()
        waiting = [
            tasks.create_task(jobs.execute_async_job(uuid4(), session_factory=tracked_factory))
            for _ in range(12)
        ]
        await asyncio.sleep(0)
        assert not opened
        waiting[0].cancel()
        release.set()
    assert len(opened) == 11
    assert set(reached) == {job.id, *(row.id for row in rows)}


async def test_recovery_does_not_cancel_other_jobs_on_claim_failure(monkeypatch, caplog):
    from app.core import job_recovery

    interrupted, healthy = uuid4(), uuid4()
    started = asyncio.Event()
    finished = []

    async def queued(factory):
        yield interrupted
        yield healthy

    async def process(job_id, **kwargs):
        if job_id == interrupted:
            await started.wait()
            raise RuntimeError("sensitive upstream message")
        started.set()
        await asyncio.sleep(0.01)
        finished.append(job_id)

    monkeypatch.setattr(job_recovery, "_unfinished", queued)
    monkeypatch.setattr(job_recovery, "execute_async_job", process)
    await asyncio.wait_for(recover_jobs(), timeout=3)
    assert finished == [healthy]
    assert "RuntimeError" in caplog.text and "sensitive" not in caplog.text


async def test_failure_keeps_transaction_lock_until_failure_is_published(pending, monkeypatch):
    factory, job, _ = pending
    transactions = []
    record = jobs._record_failure

    async def fail(db, row, report):
        transactions.append(await db.scalar(select(func.txid_current())))
        await report(31)
        raise RuntimeError("private")

    async def observe(db, *args):
        transactions.append(await db.scalar(select(func.txid_current())))
        await record(db, *args)

    monkeypatch.setattr(jobs, "_run_job", fail)
    monkeypatch.setattr(jobs, "_record_failure", observe)
    await jobs.execute_async_job(job.id, session_factory=factory)
    assert len(transactions) == 2 and transactions[0] == transactions[1]
    async with factory() as reader:
        failed = await reader.get(AsyncJob, job.id)
        assert failed.progress == 31 and failed.status == "failed"
        assert "private" not in failed.error_message


_WORKER = """
import asyncio, sys
from uuid import UUID
from sqlalchemy.ext.asyncio import create_async_engine
from app.core.config import get_settings
from app.core.database import AsyncSessionLocal
from app.core import jobs
from app.main import app
from app.models import AsyncJob

async def main(schema, job_id, mode):
    engine = create_async_engine(
        get_settings().database_url_test,
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )
    AsyncSessionLocal.configure(bind=engine)
    job_id = UUID(job_id)
    if mode == "interrupt":
        run = jobs._run_job
        async def block(db, row, report):
            await run(db, row, report)
            await report(99)
            await asyncio.Event().wait()
        jobs._run_job = block
        await jobs.execute_async_job(job_id)
        raise AssertionError("worker did not reach the interruption point")
    async with app.router.lifespan_context(app):
        async with asyncio.timeout(10):
            while True:
                async with AsyncSessionLocal() as db:
                    if (await db.get(AsyncJob, job_id)).status == "completed":
                        break
                await asyncio.sleep(.05)
    await engine.dispose()

asyncio.run(main(*sys.argv[1:]))
"""


async def test_process_restart_recovers_interrupted_projection_once(pending):
    factory, job, _ = pending
    async with factory() as reader:
        schema = await reader.scalar(select(func.current_schema()))
    args = [sys.executable, "-c", _WORKER, schema, str(job.id)]
    with subprocess.Popen([*args, "interrupt"]) as worker:
        try:
            async with asyncio.timeout(20):
                while True:
                    assert worker.poll() is None
                    async with factory() as reader:
                        if (await reader.get(AsyncJob, job.id)).progress == 99:
                            break
                    await asyncio.sleep(0.05)
        finally:
            worker.kill()
            worker.wait(timeout=5)
    async with factory() as reader:
        assert (await reader.get(AsyncJob, job.id)).status == "running"
        assert await reader.scalar(select(MemoryObservation.id)) is None
    await asyncio.to_thread(subprocess.run, [*args, "restart"], check=True, timeout=25)
    await recover_jobs(factory)
    async with factory() as reader:
        restored = await reader.get(AsyncJob, job.id)
        assert restored.status == "completed" and restored.progress == 100
        assert restored.result["observations"] == 1
        assert await reader.scalar(select(func.count()).select_from(MemoryObservation)) == 1


async def test_progress_is_visible_without_publishing_failed_memory(pending, monkeypatch):
    factory, job, source = pending
    recompute = jobs.recompute_user_memory
    seen = []

    async def fail_after_projection(db, *, user_id, progress_callback):
        async def observe(progress):
            await progress_callback(progress)
            if progress == 98:
                async with factory() as reader:
                    seen.append((await reader.get(AsyncJob, job.id)).progress)
                raise RuntimeError("worker interrupted after projection")

        return await recompute(db, user_id=user_id, progress_callback=observe)

    monkeypatch.setattr(jobs, "recompute_user_memory", fail_after_projection)
    await jobs.execute_async_job(job.id, session_factory=factory)
    async with factory() as reader:
        failed = await reader.get(AsyncJob, job.id)
        assert seen == [98] and failed.status == "failed"
        assert failed.result is None
        assert await reader.get(MemorySource, source.id) is not None
        assert await reader.scalar(select(MemoryObservation.id)) is None
        assert await reader.scalar(select(KnowledgeState.id)) is None


async def test_concurrent_source_deletion_cannot_be_overwritten_by_old_worker(pending, monkeypatch):
    factory, job, source = pending
    recompute = jobs.recompute_user_memory
    paused = asyncio.Event()
    resume = asyncio.Event()

    async def intercept(db, *, user_id, progress_callback):
        async def checkpoint(progress):
            await progress_callback(progress)
            if progress == 75:
                paused.set()
                await resume.wait()

        return await recompute(db, user_id=user_id, progress_callback=checkpoint)

    async def delete_and_rebuild(db):
        await db.execute(delete(MemorySource).where(MemorySource.id == source.id))
        newer = AsyncJob(user_id=job.user_id, job_type="memory_recompute", status="pending")
        db.add(newer)
        await db.commit()
        await jobs.execute_async_job(newer.id, session_factory=factory)
        return newer.id

    monkeypatch.setattr(jobs, "recompute_user_memory", intercept)
    async with asyncio.timeout(10), factory() as remover, asyncio.TaskGroup() as tasks:
        pid = await remover.scalar(select(func.pg_backend_pid()))
        tasks.create_task(jobs.execute_async_job(job.id, session_factory=factory))
        await paused.wait()
        deletion = tasks.create_task(delete_and_rebuild(remover))
        # Let the newer job finish first if the old worker released the source.
        # A correctly isolated rebuild blocks the delete until its own commit.
        async with factory() as monitor:
            while not deletion.done():
                if await monitor.scalar(select(func.pg_blocking_pids(pid))):
                    break
        resume.set()

    async with factory() as reader:
        for job_id in (job.id, deletion.result()):
            assert (await reader.get(AsyncJob, job_id)).status == "completed"
        assert await reader.get(MemorySource, source.id) is None
        queue = await build_review_queue(reader, user_id=job.user_id, limit=10)
        assert queue["total"] == 0
        assert await reader.scalar(select(KnowledgeState.id)) is None


async def test_exhausted_progress_pool_cannot_block_a_rebuild(pending, test_engine):
    factory, job, _ = pending
    async with factory() as db:
        schema = await db.scalar(select(func.current_schema()))
    engine = create_async_engine(
        test_engine.url,
        pool_size=1,
        max_overflow=0,
        pool_timeout=0.1,
        connect_args={"server_settings": {"search_path": f"{schema},public"}},
    )
    try:
        worker = async_sessionmaker(engine, expire_on_commit=False)
        async with asyncio.timeout(5):
            await jobs.execute_async_job(job.id, session_factory=worker)
    finally:
        await engine.dispose()
    async with factory() as reader:
        result = await reader.get(AsyncJob, job.id)
        assert result.status == "completed" and result.progress == 100
        assert result.result["observations"] == 1


@pytest.mark.parametrize("kind", ["mock_interview", "real_audio_review"])
async def test_mismatched_audio_job_never_erases_completed_turns(pending, kind):
    factory, job, _ = pending
    async with factory.begin() as db:
        session = InterviewSession(
            user_id=job.user_id,
            session_kind=kind,
            status="completed",
            audio_file_url="existing.mp3" if kind == "real_audio_review" else None,
            report_json={"total_score": 78},
        )
        db.add(session)
        await db.flush()
        turn = InterviewTurn(
            session_id=session.id,
            turn_index=1,
            quota_type="tech",
            topic_key="mysql.index",
            difficulty_level=2,
            question_text="什么是覆盖索引？",
            score=78,
        )
        stale = AsyncJob(
            user_id=job.user_id,
            job_type="asr_transcribe",
            status="pending",
            payload={"session_id": str(session.id), "storage_key": "old.mp3"},
        )
        db.add_all([turn, stale])
    await jobs.execute_async_job(stale.id, session_factory=factory)
    async with factory() as reader:
        assert (await reader.get(AsyncJob, stale.id)).status == "failed"
        assert (await reader.get(InterviewSession, session.id)).status == "completed"
        assert (await reader.get(InterviewTurn, turn.id)).score == 78


@pytest.mark.parametrize("single_speaker", [False, True])
async def test_recovery_reuses_private_asr_checkpoint(test_engine, monkeypatch, single_speaker):
    factory = async_sessionmaker(test_engine, expire_on_commit=False)
    async with factory.begin() as db:
        user = User(email="asr@example.test", name="Worker", password_hash="unused")
        db.add(user)
        await db.flush()
        session = InterviewSession(
            id=uuid4(),
            user_id=user.id,
            session_kind="real_audio_review",
            interview_type="real_audio",
            audio_file_url="private.mp3",
            status="evaluating",
        )
        payload = {"session_id": str(session.id), "storage_key": session.audio_file_url}
        job = AsyncJob(
            user_id=user.id, job_type="asr_transcribe", status="pending", payload=payload
        )
        db.add_all([session, job])

    answer = "我在缓存服务中启用了 AOF 每秒刷盘策略。"
    storage, speech, llm = AsyncMock(), AsyncMock(), AsyncMock()
    storage.get.return_value = b"ID3 test recording"
    speech.transcribe.return_value = [
        TranscriptSegment(start_seconds=0, end_seconds=2, speaker="A", text="如何持久化 Redis？"),
        TranscriptSegment(
            start_seconds=2, end_seconds=6, speaker="A" if single_speaker else "B", text=answer
        ),
    ]
    llm.complete_structured.side_effect = [
        AudioReviewSegmentation(
            interviewer_speaker="A",
            candidate_speaker="B",
            assignments=[{"id": 1, "role": "interviewer"}, {"id": 2, "role": "candidate"}],
        ),
        AudioReviewAssessment(
            turns=[
                {
                    "turn_index": 1,
                    "topic_key": "redis.persistence",
                    "score": 78,
                    "quote": answer,
                    "reference_answer": "说明持久化策略、数据风险和恢复步骤。",
                }
            ],
            ability_scores=[78] * 6,
        ),
    ]
    monkeypatch.setattr(jobs.audio_review, "create_storage_provider", lambda: storage)
    monkeypatch.setattr(jobs.audio_review, "create_speech_provider", lambda: speech)
    monkeypatch.setattr(jobs.audio_review, "create_llm_provider", lambda: llm)
    reached = asyncio.Event()

    async def pause(*args, **kwargs):
        reached.set()
        await asyncio.Event().wait()

    with monkeypatch.context() as interrupted:
        interrupted.setattr(jobs.audio_review, "resolve_transcript", pause)
        async with asyncio.timeout(10), asyncio.TaskGroup() as tasks:
            worker = tasks.create_task(jobs.execute_async_job(job.id, session_factory=factory))
            await reached.wait()
            worker.cancel()

    async with factory() as reader:
        saved = await reader.get(AsyncJob, job.id)
        assert saved.status == "running" and saved.progress == 45
        assert saved.payload["recording"]["segments"][1]["text"] == answer
        assert saved.result is None and saved.error_message is None
        pending_session = await reader.get(InterviewSession, session.id)
        assert pending_session.status == "evaluating" and pending_session.report_json is None
        assert pending_session.blueprint_json is None
        assert await reader.scalar(select(InterviewTurn.id)) is None
        assert await reader.scalar(select(MemorySource.id)) is None
        assert await reader.scalar(select(MemoryObservation.id)) is None

    await asyncio.gather(recover_jobs(factory), recover_jobs(factory))
    storage.get.assert_awaited_once()
    speech.transcribe.assert_awaited_once()
    async with factory() as reader:
        restored = await reader.get(AsyncJob, job.id)
        review = await reader.get(InterviewSession, session.id)
        if single_speaker:
            llm.complete_structured.assert_not_awaited()
            assert restored.status == review.status == "failed"
            assert restored.result == {
                "session_id": str(session.id),
                "needs_confirmation": True,
                "reason": "speaker_labels",
            }
            assert restored.payload == saved.payload
            assert answer not in restored.error_message
            assert (
                review.blueprint_json == {"needs_confirmation": True} and review.report_json is None
            )
            assert await reader.scalar(select(MemorySource.id)) is None
            assert await reader.scalar(select(InterviewTurn.id)) is None
        else:
            assert llm.complete_structured.await_count == 2
            assert restored.status == review.status == "completed" and restored.progress == 100
            assert restored.payload == payload and restored.result["report"] == review.report_json
            assert (await reader.scalars(select(InterviewTurn.answer_text))).one() == answer
            assert (await reader.scalars(select(MemorySource.ref_id))).one() == session.id
            assert await reader.scalar(select(func.count()).select_from(MemoryObservation)) == 1
