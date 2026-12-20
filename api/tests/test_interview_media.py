"""Exercise the actual browser protocols against a disposable database and a fake upstream."""

import asyncio
import json
from contextlib import asynccontextmanager
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest
from pydantic import SecretStr

from app.api.v1 import interview_media as routes
from app.core.config import get_settings
from app.core.responses import APIError
from app.core.security import create_token
from app.main import app
from app.models import User
from app.providers.llm import OpenAICompatibleProvider
from app.providers.qwen_stream import ASR_MODEL, TTS_MODEL, SpeechStreamError, TranscriptUpdate
from app.services.interview_engine import sessions
from app.services.interview_engine.prepared_audio import (
    PreparedStreams,
    prepared_dictations,
    prepared_readers,
)


class FakeProvider:
    def __init__(self, db):
        self.db = db
        self.audio = []
        self.prompts = []
        self.finished = asyncio.Event()
        self.closed = False
        self.fail = False
        self.opened = 0
        self.connected = asyncio.Event()

    async def preconnect(self, model):
        self.prepared_model = model
        assert not self.db.in_transaction()
        self.connected.set()

    async def aclose(self):
        self.closed = True

    @asynccontextmanager
    async def dictation(self):
        assert not self.db.in_transaction()
        self.opened += 1
        try:
            yield self
        finally:
            self.closed = True

    async def send_audio(self, frame):
        self.audio.append(frame)

    async def finish(self):
        self.finished.set()

    async def __aiter__(self):
        await self.finished.wait()
        yield TranscriptUpdate("已确认。临时", "已确认。")
        if self.fail:
            raise SpeechStreamError("private-provider-detail")
        yield TranscriptUpdate("已确认。", "已确认。", True)

    async def read_aloud(self, text):
        assert not self.db.in_transaction()
        self.prompts.append(text)
        try:
            if self.fail:
                raise SpeechStreamError("private-provider-detail")
            yield b"aa"
            yield b"bb"
        finally:
            self.closed = True


@pytest.fixture
async def practice(client, api_user, db_session, monkeypatch):
    uid = api_user.id
    settings = get_settings()
    monkeypatch.setattr(settings, "qwen_realtime_user_ids", frozenset([uid]))
    monkeypatch.setattr(settings, "dashscope_api_key", SecretStr("offline-key"))
    provider = FakeProvider(db_session)

    def create(api_key):
        assert api_key == "offline-key"
        return provider

    monkeypatch.setattr(routes, "QwenStream", create)
    prefs = {"qwen_dictation": True, "qwen_read_aloud": True}
    assert (await client.put("/api/v1/settings/speech", json=prefs)).status_code == 200
    response = await client.post(
        "/api/v1/interviews/sessions", json={"mode": "voice", "total_questions": 2}
    )
    snapshot = response.json()["data"]
    base = "/api/v1/interviews/sessions/" + snapshot["session"]["id"]
    turn = base + "/turns/" + snapshot["current_turn_id"]
    return SimpleNamespace(
        provider=provider,
        base=base,
        turn=turn,
        initial=snapshot,
        uid=uid,
        token=client.headers["Authorization"].removeprefix("Bearer "),
    )


async def exchange(practice, *frames, hello=None, on_write=None):
    messages = asyncio.Queue()
    messages.put_nowait({"type": "websocket.connect"})

    def enqueue(frame):
        if frame is None:
            messages.put_nowait({"type": "websocket.disconnect", "code": 1001})
            return
        key = "bytes" if isinstance(frame, bytes) else "text"
        messages.put_nowait({"type": "websocket.receive", key: frame})

    if hello is None:
        hello = {"access_token": practice.token, "expected_followup_index": 0}
    enqueue(json.dumps(hello))
    sent = []

    async def send(message):
        if message["type"] == "websocket.send":
            data = json.loads(message["text"])
            sent.append(data)
            event = data["event"]
            if event == "ready":
                for frame in frames:
                    enqueue(frame)
        elif message["type"] == "websocket.close":
            event = message["code"]
            sent.append(event)
        else:
            assert message["type"] == "websocket.accept"
            event = "accept"
        if on_write:
            await on_write(event)

    scope = {
        "type": "websocket",
        "scheme": "ws",
        "path": practice.turn + "/dictation",
        "headers": [],
        "query_string": b"",
    }
    async with asyncio.timeout(3):
        await app(scope, messages.get, send)
    return sent


FINISH = '{"event":"finish"}'
STEP = {"expected_followup_index": 0}


async def test_preconnect_is_private_bounded_and_single_use():
    pool = PreparedStreams(capacity=1)
    uid, sid, tid = uuid4(), uuid4(), uuid4()
    reader = FakeProvider(SimpleNamespace(in_transaction=lambda: False))
    slot = pool.start(uid, lambda: reader)
    assert pool.start(uid, lambda: reader) is None
    assert pool.start(uuid4(), lambda: reader) is None
    key = (sid, tid, 1)
    assert await pool.take(uid, key) is None
    slot.target = key
    assert await pool.take(uuid4(), key) is None
    assert await pool.take(uid, (uuid4(), tid, 1)) is None
    assert await pool.take(uid, (sid, uuid4(), 1)) is None
    assert await pool.take(uid, (sid, tid, 0)) is None
    assert await pool.take(uid, key) is reader
    assert await pool.take(uid, key) is None
    await pool.close()
    assert not reader.closed and not reader.prompts
    await reader.aclose()


@pytest.mark.parametrize("cancel", [True, False])
async def test_retired_preparation_cannot_be_claimed_before_timer_runs(cancel):
    pool = PreparedStreams()
    uid = uuid4()
    reader = FakeProvider(SimpleNamespace(in_transaction=lambda: False))
    slot = pool.start(uid, lambda: reader)
    slot.target = uuid4(), uuid4(), 0
    await asyncio.wait_for(slot.ready.wait(), timeout=1)
    if cancel:
        slot.cancel()
    else:
        slot.expires_at = asyncio.get_running_loop().time() - 1
    assert await pool.take(uid, slot.target) is None
    await pool.close()
    assert reader.closed and not reader.prompts


async def test_abandoned_preparation_expires_without_synthesis():
    pool = PreparedStreams(lifetime=0.01)
    uid = uuid4()
    reader = FakeProvider(SimpleNamespace(in_transaction=lambda: False))
    slot = pool.start(uid, lambda: reader)
    await asyncio.wait_for(slot.task, timeout=1)
    assert reader.closed and not reader.prompts
    assert pool.start(uid, lambda: reader) is not None
    await pool.close()


async def test_waiting_for_handshake_can_be_cancelled_without_a_paid_task():
    pool = PreparedStreams()
    reader = FakeProvider(None)
    uid = uuid4()

    async def blocked(model):
        reader.connected.set()
        await asyncio.Future()

    reader.preconnect = blocked
    slot = pool.start(uid, lambda: reader)
    slot.target = uuid4(), uuid4(), 0
    await reader.connected.wait()
    consumer = asyncio.create_task(pool.take(uid, slot.target))
    await asyncio.sleep(0)
    consumer.cancel()
    with pytest.raises(asyncio.CancelledError):
        await consumer
    await pool.close()
    assert reader.closed and not reader.prompts and not reader.opened


async def test_failed_handshake_falls_back_without_sending_text():
    async def unavailable(model):
        raise SpeechStreamError("failed")

    pool = PreparedStreams()
    uid = uuid4()
    reader = FakeProvider(None)
    reader.preconnect = unavailable
    slot = pool.start(uid, lambda: reader)
    slot.target = uuid4(), uuid4(), 0
    assert await pool.take(uid, slot.target) is None
    await pool.close()


async def test_stalled_first_handshake_allows_one_cold_playback(client, practice, monkeypatch):
    pending = FakeProvider(None)

    async def stalled(model):
        pending.connected.set()
        await asyncio.Future()

    pending.preconnect = stalled
    monkeypatch.setattr(prepared_readers, "_WAIT_SECONDS", 0.01)
    slot = prepared_readers.start(practice.uid, lambda: pending)
    first = practice.initial["turns"][0]
    slot.target = UUID(practice.initial["session"]["id"]), UUID(first["id"]), 0
    try:
        async with asyncio.timeout(2):
            await pending.connected.wait()
            response = await client.post(practice.turn + "/read-aloud", json=STEP)
        assert response.content == b"aabb"
        assert practice.provider.prompts == [first["question_text"]]
        assert slot.task.cancelled() and pending.closed and not pending.prompts
    finally:
        await prepared_readers.close()


async def test_session_creation_does_not_wait_for_first_prompt_handshake(
    client, practice, monkeypatch
):
    provider = practice.provider
    connect = provider.preconnect
    release = asyncio.Event()

    async def slow_handshake(model):
        await connect(model)
        await release.wait()

    monkeypatch.setattr(provider, "preconnect", slow_handshake)
    body = {"mode": "voice", "prepare_read_aloud": True, "total_questions": 2}
    try:
        async with asyncio.timeout(3):
            response = await client.post("/api/v1/interviews/sessions", json=body)
            assert response.status_code == 201
            await provider.connected.wait()
        assert provider.prepared_model == TTS_MODEL
        assert not provider.prompts and not provider.audio
        snapshot = response.json()["data"]
        sid = snapshot["session"]["id"]
        first, second = snapshot["turns"]
        assert first["id"] == snapshot["current_turn_id"]
        release.set()
        assert await prepared_readers.take(practice.uid, (UUID(sid), UUID(second["id"]), 0)) is None
        monkeypatch.setattr(routes, "_provider", lambda: pytest.fail("missed first prompt socket"))
        path = f"/api/v1/interviews/sessions/{sid}/turns/{first['id']}/read-aloud"
        prefs = "/api/v1/settings/speech"
        await client.put(prefs, json={"qwen_read_aloud": False})
        assert (await client.post(path, json=STEP)).status_code == 403
        assert not provider.prompts
        await client.put(prefs, json={"qwen_read_aloud": True})
        assert (await client.post(path, json=STEP)).content == b"aabb"
        assert provider.prompts == [first["question_text"]] and provider.closed
    finally:
        await prepared_readers.close()


async def test_first_prompt_requires_voice_opt_in_and_authorized_reader(
    client, practice, monkeypatch
):
    def unexpected(*args, **kwargs):
        pytest.fail("unexpected preconnection")

    monkeypatch.setattr(prepared_readers, "start", unexpected)
    path = "/api/v1/interviews/sessions"
    voice = {"mode": "voice", "total_questions": 1}
    request = {**voice, "prepare_read_aloud": True}
    invalid = {**voice, "prepare_read_aloud": "true"}
    assert (await client.post(path, json=invalid)).status_code == 400
    assert (await client.post(path, json=voice)).status_code == 201
    assert (await client.post(path, json={**request, "mode": "text"})).status_code == 201
    await client.put("/api/v1/settings/speech", json={"qwen_read_aloud": False})
    assert (await client.post(path, json=request)).status_code == 201
    await client.put("/api/v1/settings/speech", json={"qwen_read_aloud": True})
    monkeypatch.setattr(get_settings(), "qwen_realtime_user_ids", frozenset())
    assert (await client.post(path, json=request)).status_code == 201


@pytest.mark.parametrize("consent,requested", [(False, True), (True, False), (True, True)])
async def test_only_current_authorized_answer_can_warm_a_reader(
    client, practice, monkeypatch, consent, requested
):
    provider = practice.provider
    if not consent:
        await client.put("/api/v1/settings/speech", json={"qwen_read_aloud": False})
    monkeypatch.setattr(sessions, "_evaluation_provider", lambda _: object())

    async def grade(*_):
        if consent and requested:
            await asyncio.wait_for(provider.connected.wait(), timeout=1)
        assert not provider.prompts
        return sessions.TurnEvalLLMResult(
            score=35,
            strengths=[],
            improvements=[],
            needs_followup=True,
            followup_question="你如何确认收益？",
        )

    monkeypatch.setattr(sessions, "_model_evaluation", grade)
    path = practice.turn
    data = {**STEP, "answer_text": "我测过延迟。", "prepare_read_aloud": requested}
    try:
        wrong = {**data, "expected_followup_index": 1}
        assert (await client.post(path + "/answer", json=wrong)).status_code == 409
        assert not provider.connected.is_set()
        assert (await client.post(path + "/answer", json=data)).status_code == 200
        assert provider.connected.is_set() == (consent and requested)
        assert not provider.prompts
        if consent and requested:
            monkeypatch.setattr(routes, "_provider", lambda: pytest.fail("missed prepared socket"))
            assert (await client.post(path + "/read-aloud", json=STEP)).status_code == 409
            res = await client.post(path + "/read-aloud", json={"expected_followup_index": 1})
            assert res.content == b"aabb" and provider.prompts == ["你如何确认收益？"]
            assert provider.closed
    finally:
        await prepared_readers.close()


@pytest.mark.parametrize("mode", ["voice", "text"])
async def test_switching_mode_controls_current_grading_without_changing_session(
    client, practice, monkeypatch, mode
):
    model = OpenAICompatibleProvider(
        base_url="https://api.deepseek.com", api_key="offline", default_model="deepseek-flash"
    )
    monkeypatch.setattr(sessions, "_evaluation_provider", lambda _: model)

    async def grade(provider, *_):
        assert (provider is model) is (mode == "text")
        return sessions.TurnEvalLLMResult(
            score=90,
            strengths=[],
            improvements=[],
            needs_followup=False,
            followup_question=None,
        )

    monkeypatch.setattr(sessions, "_model_evaluation", grade)
    data = {**STEP, "answer_text": "我测过延迟。", "interaction_mode": mode}
    answer = await client.post(practice.turn + "/answer", json=data)
    assert answer.status_code == 200 and not practice.provider.connected.is_set()
    snapshot = (await client.get(practice.base)).json()["data"]
    assert snapshot["session"]["blueprint"]["mode"] == "voice"


@pytest.mark.parametrize("enabled,requested", [(True, True), (True, False), (False, True)])
async def test_playback_can_only_prepare_an_authorized_dictation(
    client, practice, monkeypatch, enabled, requested
):
    if not enabled:
        await client.put("/api/v1/settings/speech", json={"qwen_dictation": False})
    path = practice.turn + "/read-aloud"
    provider = practice.provider
    try:
        assert (
            await client.post(path, json={**STEP, "prepare_dictation": "yes"})
        ).status_code == 400
        assert (
            await client.post(path, json={**STEP, "prepare_dictation": requested})
        ).status_code == 200
        await asyncio.sleep(0)
        assert provider.connected.is_set() == (enabled and requested)
        assert not provider.opened and not provider.audio
        if enabled and requested:
            assert provider.prepared_model == ASR_MODEL
            monkeypatch.setattr(routes, "_provider", lambda: pytest.fail("missed warm dictation"))
            await client.put("/api/v1/settings/speech", json={"qwen_dictation": False})
            assert (await exchange(practice))[-1] == 4403
            assert not provider.opened
            await client.put("/api/v1/settings/speech", json={"qwen_dictation": True})
            assert (await exchange(practice, b"aa", FINISH))[-1] == 1000
            assert provider.opened == 1
    finally:
        await prepared_dictations.close()


@pytest.mark.parametrize("enabled,requested", [(False, True), (True, False), (True, True)])
async def test_finish_prepares_only_the_matching_automatic_answer(
    client, practice, monkeypatch, enabled, requested
):
    if not enabled:
        await client.put("/api/v1/settings/speech", json={"qwen_read_aloud": False})
    provider = practice.provider
    finish = json.dumps({"event": "finish", "prepare_read_aloud": requested})
    try:
        assert (await exchange(practice, b"aa", finish))[-1] == 1000
        await asyncio.sleep(0)
        assert provider.connected.is_set() == (enabled and requested)
        assert not provider.prompts
        assert (await client.get(practice.base)).json()["data"] == practice.initial
        if not enabled or not requested:
            return
        key = UUID(practice.initial["session"]["id"]), UUID(practice.initial["current_turn_id"]), 0
        assert await prepared_readers.take(practice.uid, key) is None
        wrong = key[0], key[1], 1
        assert prepared_readers.start(practice.uid, routes._provider, resume=wrong) is None
        monkeypatch.setattr(routes, "_provider", lambda: pytest.fail("must reuse early socket"))
        monkeypatch.setattr(sessions, "_evaluation_provider", lambda _: object())

        async def grade(*_):
            return sessions.TurnEvalLLMResult(
                score=35,
                strengths=[],
                improvements=[],
                needs_followup=True,
                followup_question="你如何确认收益？",
            )

        monkeypatch.setattr(sessions, "_model_evaluation", grade)
        data = {**STEP, "answer_text": "我测过延迟。", "prepare_read_aloud": True}
        assert (await client.post(practice.turn + "/answer", json=data)).status_code == 200
        assert prepared_readers.start(practice.uid, routes._provider, resume=key) is None
        assert not provider.prompts
        response = await client.post(
            practice.turn + "/read-aloud", json={"expected_followup_index": 1}
        )
        assert response.content == b"aabb" and provider.prompts == ["你如何确认收益？"]
    finally:
        await prepared_readers.close()


async def test_finish_rejects_ambiguous_preparation_flag(practice):
    finish = json.dumps({"event": "finish", "prepare_read_aloud": "false"})
    assert (await exchange(practice, b"aa", finish))[-1] == 4400
    assert not practice.provider.connected.is_set() and not practice.provider.prompts


async def test_dictation_is_a_draft_and_never_answers_or_scores(client, practice):
    events = await exchange(practice, bytes(3200), b"aa", FINISH)
    assert events == [
        {"event": "ready"},
        {"event": "preview", "text": "已确认。临时", "confirmed": "已确认。"},
        {"event": "final", "text": "已确认。", "confirmed": "已确认。"},
        1000,
    ]
    assert practice.provider.closed and practice.provider.audio == [bytes(3200), b"aa"]
    assert (await client.get(practice.base)).json()["data"] == practice.initial


@pytest.mark.parametrize("bad", [b"", b"a", bytes(6402), "{}", FINISH, '{"event":"submit"}'])
async def test_invalid_or_empty_input_cannot_finish(practice, bad):
    events = await exchange(practice, bad)
    assert events[1]["event"] == "error" and events[-1] == 4400
    assert practice.provider.closed and not practice.provider.finished.is_set()


async def test_provider_error_keeps_confirmed_preview_but_has_no_final(practice):
    practice.provider.fail = True
    events = await exchange(practice, b"aa", FINISH)
    assert [e["event"] for e in events[:-1]] == ["ready", "preview", "error"]
    assert events[1]["confirmed"] == "已确认。"
    assert events[-1] == 1011 and "private" not in str(events)
    assert practice.provider.closed


async def test_disconnect_cancels_waiting_provider_and_releases_slot(practice):
    assert await exchange(practice, b"aa", None) == [{"event": "ready"}]
    assert practice.provider.closed and not practice.provider.finished.is_set()
    assert (await exchange(practice, b"aa", FINISH))[-1] == 1000


@pytest.mark.parametrize("stalled", ["accept", "ready", "preview", "final", "error", 1000, 1011])
async def test_stalled_dictation_write_is_terminal(practice, monkeypatch, stalled):
    monkeypatch.setattr(routes, "_SEND_TIMEOUT", 0.02)
    practice.provider.fail = stalled in ("error", 1011)
    writes = []

    async def stall(event):
        writes.append(event)
        if event == stalled:
            await asyncio.Future()

    await exchange(practice, b"aa", FINISH, on_write=stall)
    assert writes.count(stalled) == 1 and writes[-1] == stalled
    if stalled == "accept":
        assert not practice.provider.opened
    else:
        assert practice.provider.closed
    assert (practice.uid, "qwen_dictation") not in routes.slots.active


async def test_disconnect_interrupts_a_pending_dictation_write(practice):
    cancelled = asyncio.Event()

    async def stall(event):
        if event == "ready":
            try:
                await asyncio.Future()
            finally:
                cancelled.set()

    assert await exchange(practice, None, on_write=stall) == [{"event": "ready"}]
    assert cancelled.is_set() and practice.provider.closed
    assert (practice.uid, "qwen_dictation") not in routes.slots.active


async def test_cancelling_dictation_during_preview_releases_provider_and_slot(practice):
    blocked = asyncio.Event()

    async def stall(event):
        if event == "preview":
            blocked.set()
            await asyncio.Future()

    async with asyncio.timeout(2), asyncio.TaskGroup() as group:
        request = group.create_task(exchange(practice, b"aa", FINISH, on_write=stall))
        await blocked.wait()
        request.cancel()
    assert request.cancelled() and practice.provider.closed
    assert (practice.uid, "qwen_dictation") not in routes.slots.active


async def test_authentication_and_stale_steps_are_checked_before_connecting(client, practice):
    for token in ("invalid", create_token(str(practice.uid), token_type="refresh")):
        assert (await exchange(practice, hello={**STEP, "access_token": token}))[-1] == 4401
    for hello in ({"access_token": practice.token}, {"expected_followup_index": True}):
        assert (await exchange(practice, hello=hello))[-1] == 4400
    wrong = {"expected_followup_index": 1}
    assert (await exchange(practice, hello={**wrong, "access_token": practice.token}))[-1] == 4409
    assert (await client.post(practice.turn + "/read-aloud", json=wrong)).status_code == 409
    assert (await client.post(practice.turn + "/skip", json=STEP)).status_code == 200
    assert (await exchange(practice))[-1] == 4409
    assert not practice.provider.opened and not practice.provider.prompts


async def test_no_access_to_other_users_prompts(client, practice, db_session, monkeypatch):
    other = User(id=uuid4(), email="second@local.test", name="另一位", password_hash="unused")
    other.preferences = {"_speech_config": {"qwen_dictation": True, "qwen_read_aloud": True}}
    db_session.add(other)
    await db_session.commit()
    monkeypatch.setattr(get_settings(), "qwen_realtime_user_ids", frozenset([other.id]))
    token = create_token(str(other.id), token_type="access")
    assert (await exchange(practice, hello={**STEP, "access_token": token}))[-1] == 4404
    client.headers["Authorization"] = f"Bearer {token}"
    assert (await client.post(practice.turn + "/read-aloud", json=STEP)).status_code == 404
    assert not practice.provider.opened and not practice.provider.prompts


async def test_revocation_or_disabled_preferences_prevent_streams(client, practice, monkeypatch):
    path = practice.turn + "/read-aloud"
    cfg = {"qwen_dictation": False, "qwen_read_aloud": False}
    await client.put("/api/v1/settings/speech", json=cfg)
    assert (await exchange(practice))[-1] == 4403
    assert (await client.post(path, json=STEP)).status_code == 403
    await client.put("/api/v1/settings/speech", json={"qwen_dictation": True})
    monkeypatch.setattr(get_settings(), "qwen_realtime_user_ids", frozenset())
    assert (await exchange(practice))[-1] == 4403
    assert not practice.provider.opened and not practice.provider.prompts


async def test_read_aloud_uses_only_the_persisted_prompt_and_has_no_side_effect(client, practice):
    path = practice.turn + "/read-aloud"
    for bad in ({}, {**STEP, "text": "任意文字"}, {"expected_followup_index": False}):
        assert (await client.post(path, json=bad)).status_code == 400
    response = await client.post(path, json=STEP)
    assert response.status_code == 200 and response.content == b"aabb"
    assert response.headers["content-type"] == "audio/pcm"
    assert response.headers["cache-control"] == "no-store"
    first, wait = response.headers["server-timing"].split(", ")
    assert first.startswith("audio_first;dur=") and wait.startswith("preconnect_wait;dur=")
    assert int(first.split("=")[1]) >= int(wait.split("=")[1]) >= 0
    assert practice.provider.closed
    assert practice.provider.prompts == [practice.initial["turns"][0]["question_text"]]
    assert (await client.get(practice.base)).json()["data"] == practice.initial
    practice.provider.fail = True
    response = await client.post(path, json=STEP)
    assert response.status_code == 503 and "private" not in response.text


async def test_reader_follows_the_versioned_followup_without_replaying_the_base(client, practice):
    answer = await client.post(practice.turn + "/answer", json={**STEP, "answer_text": "查日志"})
    assert answer.status_code == 200
    assert answer.headers["server-timing"].startswith("turn;dur=")
    assert answer.headers["server-timing"].removeprefix("turn;dur=").isdigit()
    current = (await client.get(practice.base)).json()["data"]
    followup = current["turns"][0]["followups"][0]["question"]
    path = practice.turn + "/read-aloud"
    assert (await client.post(path, json=STEP)).status_code == 409
    response = await client.post(path, json={"expected_followup_index": 1})
    assert response.status_code == 200 and practice.provider.prompts == [followup]


@pytest.mark.parametrize("started", [True, False])
async def test_disconnect_stops_synthesis_even_before_first_audio(practice, monkeypatch, started):
    provider = practice.provider
    waiting = asyncio.Event()
    messages = []

    async def delayed(text):
        try:
            if started:
                yield b"aa"
            waiting.set()
            await asyncio.Future()
        finally:
            provider.closed = True

    async def receive():
        await waiting.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        messages.append(message)

    monkeypatch.setattr(provider, "read_aloud", delayed)
    response = routes.QuestionAudio(practice.uid, "题目")
    async with asyncio.timeout(1):
        await response({"type": "http"}, receive, send)
    assert provider.closed and bool(messages) == started
    assert (practice.uid, "qwen_read_aloud") not in routes.slots.active


async def test_reject_overlapping_or_burst_audio_before_paying_again(client, practice):
    with routes.slots.acquire(practice.uid, "qwen_dictation"):
        assert (await exchange(practice))[-1] == 4429
    with routes.slots.acquire(practice.uid, "qwen_read_aloud"):
        assert (await client.post(practice.turn + "/read-aloud", json=STEP)).status_code == 429
    assert not practice.provider.opened and not practice.provider.prompts
    events = await exchange(practice, *([bytes(6400)] * 15))
    assert events[-1] == 4429 and practice.provider.closed
    assert not practice.provider.finished.is_set()


def test_audio_and_attempt_limits_expire(monkeypatch):
    budget = routes.AudioBudget(size=180 * 32000)
    with pytest.raises(APIError) as error:
        budget.account(b"aa")
    assert error.value.status_code == 413
    slots = routes.MediaSlots()
    uid = uuid4()
    monkeypatch.setattr("app.services.interview_engine.media.monotonic", lambda: 1.0)
    for _ in range(20):
        with slots.acquire(uid, "qwen_dictation"):
            pass
    with pytest.raises(APIError), slots.acquire(uid, "qwen_read_aloud"):
        pytest.fail("Rate limit did not apply")
    monkeypatch.setattr("app.services.interview_engine.media.monotonic", lambda: 61.0)
    with slots.acquire(uid, "qwen_dictation"):
        assert len(slots.active) == 1


async def test_midstream_failure_must_not_send_normal_eof_through_middleware(practice, monkeypatch):
    async def interrupted(text):
        yield b"aa"
        raise SpeechStreamError("interrupted")

    monkeypatch.setattr(practice.provider, "read_aloud", interrupted)
    requests = asyncio.Queue()
    requests.put_nowait({"type": "http.request", "body": json.dumps(STEP).encode()})
    sent = []

    async def send(event):
        sent.append(event)

    scope = {
        "type": "http",
        "method": "POST",
        "path": practice.turn + "/read-aloud",
        "query_string": b"",
        "headers": [
            (b"authorization", f"Bearer {practice.token}".encode()),
            (b"content-type", b"application/json"),
        ],
    }
    async with asyncio.timeout(2):
        with pytest.raises(SpeechStreamError):
            await app(scope, requests.get, send)
    assert sent[0]["status"] == 200 and b"x-request-id" in dict(sent[0]["headers"])
    assert sent[1:] == [{"type": "http.response.body", "body": b"aa", "more_body": True}]
    assert (practice.uid, "qwen_read_aloud") not in routes.slots.active


async def test_slow_client_cannot_hold_the_speech_slot(practice, monkeypatch):
    monkeypatch.setattr(routes, "_SEND_TIMEOUT", 0.02)

    async def blocked(*args):
        await asyncio.Future()

    response = routes.QuestionAudio(practice.uid, "题目")
    async with asyncio.timeout(1):
        with pytest.raises(TimeoutError):
            await response({"type": "http"}, blocked, blocked)
    assert practice.provider.closed
    assert (practice.uid, "qwen_read_aloud") not in routes.slots.active
