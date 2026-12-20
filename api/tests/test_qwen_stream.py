"""Offline duplex protocol replays. No microphone, network, or real credentials."""

import asyncio
import json
import logging
from unittest.mock import Mock
from uuid import UUID, uuid4

import pytest

from app.api.v1 import interview_media as media
from app.providers import qwen_stream as qwen
from app.services.interview_engine.prepared_audio import PreparedStreams


def event(name, output=None, usage=None):
    return {"header": {"event": name}, "payload": {"output": output, "usage": usage}}


def sentence(index, text, end):
    return event(
        "result-generated", {"sentence": {"sentence_id": index, "text": text, "sentence_end": end}}
    )


class Replay:
    close_code = None

    def __init__(self):
        self.sent = []
        self.frames = asyncio.Queue()
        self.closed = False
        self.opens = 0
        self.closes = 0

    def queue(self, *frames):
        for frame in frames:
            self.frames.put_nowait(frame)

    async def send(self, frame):
        self.sent.append(frame if isinstance(frame, bytes) else json.loads(frame))

    async def recv(self):
        frame = await self.frames.get()
        if isinstance(frame, Exception):
            raise frame
        if isinstance(frame, dict):
            frame["header"].setdefault("task_id", self.sent[0]["header"]["task_id"])
            return json.dumps(frame)
        return frame

    async def close(self):
        self.closes += 1
        self.closed = True


@pytest.fixture(autouse=True)
def socket(monkeypatch):
    replay = Replay()

    async def connect(url, **kwargs):
        assert url == "wss://dashscope.aliyuncs.com/api-ws/v1/inference"
        assert kwargs["additional_headers"]["Authorization"] == "Bearer test-only"
        assert not replay.closed
        replay.opens += 1
        return replay

    monkeypatch.setattr(qwen, "connect", connect)
    return replay


async def test_stream_replaces_partials_sorts_sentences_and_waits_for_completion(socket, caplog):
    caplog.set_level(logging.INFO, logger=qwen.__name__)
    socket.queue(
        event("task-started"),
        event("result-generated", {"sentence": {"heartbeat": True, "sentence_id": 0}}),
        sentence(1, "", False),
        sentence(1, "我负责经", False),
        sentence(1, "我负责京", False),
        sentence(1, "我负责京东。", True),
        sentence(1, "我负责京东。", True),
        sentence(3, "服务。", True),
        sentence(2, "搜索", True),
        event("task-finished", usage={"input_tokens": 94, "output_tokens": 13}),
    )
    async with qwen.QwenStream("test-only").dictation() as stream:
        await stream.send_audio(bytes(3200))
        updates = aiter(stream)
        assert await anext(updates) == qwen.TranscriptUpdate("我负责经", "")
        assert await anext(updates) == qwen.TranscriptUpdate("我负责京", "")
        assert await anext(updates) == qwen.TranscriptUpdate("我负责京东。", "我负责京东。")
        await stream.finish()
        tail = [u async for u in updates]
    assert all(not u.final for u in tail[:-1])
    assert tail[-1] == qwen.TranscriptUpdate(
        "我负责京东。搜索服务。", "我负责京东。搜索服务。", True
    )
    request, audio, finish = socket.sent
    assert UUID(request["header"]["task_id"])
    assert request["payload"] == {
        "task_group": "audio",
        "task": "asr",
        "function": "recognition",
        "model": "qwen-audio-3.1-asr-flash-streaming",
        "parameters": {"format": "pcm", "sample_rate": 16000, "heartbeat": True},
        "input": {},
    }
    assert audio == bytes(3200)
    assert finish == {
        "header": {**request["header"], "action": "finish-task"},
        "payload": {"input": {}},
    }
    assert socket.closed
    assert "京东" not in caplog.text
    assert caplog.records[-1].speech["audio_ms"] == 100
    assert caplog.records[-1].speech["usage"] == {"input_tokens": 94, "output_tokens": 13}


@pytest.mark.parametrize(
    "frame",
    [
        b"pcm-instead-of-asr",
        "{}",
        "{malformed",
        {"header": {"event": "task-finished", "task_id": "wrong"}},
        {"header": {"event": "task-failed", "error_message": "private"}},
        event("task-started"),
        event("unknown"),
        sentence(1, "仍在修改", False),
        sentence(1, "伪造", "true"),
        sentence(3, "缺少第二句", True),
        sentence(2, "未完成", False),
        sentence(2, "A" * 10001, True),
        OSError("private"),
        TimeoutError("private"),
    ],
    ids=lambda frame: type(frame).__name__,
)
async def test_invalid_results_or_disconnect_never_publish_a_final(socket, frame, caplog):
    caplog.set_level(logging.INFO, logger=qwen.__name__)
    socket.queue(
        event("task-started"), sentence(1, "第一句。", True), frame, event("task-finished")
    )
    received = []
    with pytest.raises(qwen.SpeechStreamError) as exc:
        async with qwen.QwenStream("test-only").dictation() as stream:
            await stream.send_audio(bytes(32))
            await stream.finish()
            async for update in stream:
                received.append(update)
    assert received[0].confirmed == "第一句。"
    assert not any(item.final for item in received)
    assert socket.closed
    assert "private" not in str(exc.value) + caplog.text
    assert caplog.records[-1].speech["status"] == "failed"


async def test_asr_rejects_early_completion_and_extra_input(socket):
    socket.queue(event("task-started"), sentence(1, "提前结束", True), event("task-finished"))
    async with qwen.QwenStream("test-only").dictation() as stream:
        with pytest.raises(qwen.SpeechStreamError):
            await stream.send_audio(b"\x01")
        await stream.send_audio(bytes(32))
        with pytest.raises(qwen.SpeechStreamError):
            async for update in stream:
                assert not update.final
    assert len(socket.sent) == 2
    assert socket.closed


async def test_no_auto_submit_on_silence_or_second_finish(socket):
    socket.queue(event("task-started"), event("task-finished"))
    async with qwen.QwenStream("test-only").dictation() as stream:
        await stream.send_audio(bytes(32))
        await stream.finish()
        with pytest.raises(qwen.SpeechStreamError):
            await stream.send_audio(bytes(32))
        with pytest.raises(qwen.SpeechStreamError):
            await stream.finish()
        with pytest.raises(qwen.SpeechStreamError):
            await anext(aiter(stream))
    assert len(socket.sent) == 3


async def test_tts_deduplicates_cumulative_metrics_and_preserves_pcm_samples(socket, caplog):
    caplog.set_level(logging.INFO, logger=qwen.__name__)
    socket.queue(
        event("task-started"),
        event("result-generated", {"usage": {"input_tokens": 3}}),
        b"\x01\x02\x03",
        event("result-generated", {"usage": {"input_tokens": 4}}),
        b"\x04\x05\x06",
        event(
            "task-finished",
            {"usage": {"input_tokens": 7}},
            {"input_tokens": 9, "characters": 12, "debug": "sensitive", "total_tokens": -1},
        ),
    )
    chunks = [chunk async for chunk in qwen.QwenStream("test-only").read_aloud("私人问题")]
    assert b"".join(chunks) == bytes(range(1, 7))
    assert all(len(chunk) % 2 == 0 for chunk in chunks)
    start, text, finish = socket.sent
    assert start["payload"]["model"] == "qwen-audio-3.1-tts-flash"
    assert start["payload"]["parameters"] == {
        "text_type": "PlainText",
        "voice": "xieshurou_v3.1",
        "format": "pcm",
        "sample_rate": 24000,
    }
    assert start["header"]["action"] == "run-task"
    assert text["header"] == {**start["header"], "action": "continue-task"}
    assert text["payload"] == {"input": {"text": "私人问题"}}
    assert finish["header"] == {**start["header"], "action": "finish-task"}
    assert socket.closed
    assert len(caplog.records) == 1
    stats = caplog.records[0].speech
    assert stats["task_id"] == start["header"]["task_id"]
    assert stats["usage"] == {"input_tokens": 9, "characters": 12}
    assert stats["preconnected"] is False and stats["preconnect_ms"] is None
    assert 0 <= stats["connected_ms"] <= stats["ready_ms"] <= stats["first_ms"] <= stats["total_ms"]
    assert not any(
        secret in caplog.text + str(stats) for secret in ["sensitive", "私人问题", "test-only"]
    )


async def test_asr_handshake_does_not_start_a_task_or_send_audio_before_consumption(socket):
    provider = qwen.QwenStream("test-only")
    await provider.preconnect(qwen.ASR_MODEL)
    assert socket.opens == 1 and not socket.sent
    socket.queue(event("task-started"), sentence(1, "短句", True), event("task-finished"))
    async with provider.dictation() as stream:
        await stream.send_audio(b"aa")
        await stream.finish()
        updates = [r async for r in stream]
    assert updates[-1].final and updates[-1].text == "短句"
    assert socket.opens == socket.closes == 1
    assert socket.sent[0]["payload"]["model"] == qwen.ASR_MODEL


async def test_typed_reply_transfers_only_the_ready_handshake_to_the_committed_question(socket):
    mic = PreparedStreams(model=qwen.ASR_MODEL, lifetime=15)
    playback = PreparedStreams(dictations=mic)
    uid, sid, tid = uuid4(), uuid4(), uuid4()
    source, target = (sid, tid, 1), (sid, uuid4(), 0)
    provider = qwen.QwenStream("test-only")
    try:
        idle = mic.start(uid, lambda: provider)
        idle.target = source
        await asyncio.wait_for(idle.ready.wait(), 1)
        slot = playback.start(uid, lambda: pytest.fail("unexpected handshake"), resume=source)
        await asyncio.wait_for(slot.ready.wait(), 1)
        assert not socket.sent
        assert await mic.take(uid, source) is None
        assert await playback.take(uid, target) is None
        slot.target = target
        assert await playback.take(uid, source) is None
        assert await playback.take(uid, target) is provider
        assert await playback.take(uid, target) is None
        await mic.close()
        assert not socket.closed
        socket.queue(event("task-started"), b"aa", event("task-finished"))
        assert [frame async for frame in provider.read_aloud("新题")] == [b"aa"]
        assert socket.opens == socket.closes == 1
        assert socket.sent[0]["payload"]["model"] == qwen.TTS_MODEL
        assert socket.sent[1]["payload"]["input"] == {"text": "新题"}
        assert not provider.reserve_for_playback()
    finally:
        await mic.close()
        await playback.close()
        await provider.aclose()


@pytest.mark.parametrize("reason", ["account", "question", "step", "expiry", "peer", "cancel"])
async def test_unavailable_dictation_is_not_adopted(socket, reason):
    uid, sid, tid = uuid4(), uuid4(), uuid4()
    key = (sid, tid, 0)
    mic = PreparedStreams(model=qwen.ASR_MODEL, lifetime=2 if reason == "expiry" else 15)
    playback = PreparedStreams(dictations=mic)
    provider = qwen.QwenStream("test-only")
    try:
        idle = mic.start(uid, lambda: provider)
        idle.target = key
        await asyncio.wait_for(idle.ready.wait(), 1)
        if reason == "peer":
            socket.close_code = 1000
        if reason == "cancel":
            idle.cancel()
        user = uuid4() if reason == "account" else uid
        prompt = (sid, uuid4() if reason == "question" else tid, int(reason == "step"))
        assert await playback._unused_dictation(user, prompt) is None
        if reason not in ("peer", "cancel"):
            assert idle.reader is provider
    finally:
        await playback.close()
        await mic.close()
    assert socket.opens == socket.closes == 1 and not socket.sent


@pytest.mark.parametrize("claim_mic", [False, True])
async def test_inflight_handshake_has_only_one_owner(socket, monkeypatch, claim_mic):
    uid, key = uuid4(), (uuid4(), uuid4(), 0)
    mic = PreparedStreams(model=qwen.ASR_MODEL, lifetime=15)
    playback = PreparedStreams(dictations=mic)
    provider = qwen.QwenStream("test-only")
    gate = asyncio.Event()
    connect = provider.preconnect

    async def handshake(model):
        await gate.wait()
        await connect(model)

    monkeypatch.setattr(provider, "preconnect", handshake)
    try:
        idle = mic.start(uid, lambda: provider)
        idle.target = key
        if claim_mic:
            waiter = asyncio.create_task(mic.take(uid, key))
            await asyncio.sleep(0)
        task = asyncio.create_task(playback._unused_dictation(uid, key))
        await asyncio.sleep(0)
        gate.set()
        if claim_mic:
            assert await waiter is provider
            assert await task is None
        else:
            assert await task is provider
            assert await mic.take(uid, key) is None
    finally:
        await playback.close()
        await mic.close()
        await provider.aclose()
    assert socket.opens == socket.closes == 1 and not socket.sent


@pytest.mark.parametrize("early", [True, False])
async def test_cancelled_evaluation_closes_idle_socket_once_before_or_after_transfer(socket, early):
    uid, key = uuid4(), (uuid4(), uuid4(), 0)
    mic = PreparedStreams(model=qwen.ASR_MODEL, lifetime=15)
    playback = PreparedStreams(dictations=mic)
    try:
        idle = mic.start(uid, lambda: qwen.QwenStream("test-only"))
        idle.target = key
        await asyncio.wait_for(idle.ready.wait(), 1)
        slot = playback.start(uid, lambda: pytest.fail("unexpected handshake"), resume=key)
        if not early:
            await asyncio.wait_for(slot.ready.wait(), 1)
        slot.cancel()
    finally:
        await playback.close()
        await mic.close()
    assert socket.opens == socket.closes == 1 and not socket.sent


async def test_expired_idle_socket_is_replaced_before_the_only_task(socket, monkeypatch):
    provider = qwen.QwenStream("test-only")
    await provider.preconnect()
    socket.close_code = 1000
    fresh = Replay()

    async def replacement():
        return fresh

    monkeypatch.setattr(provider, "_connect", replacement)
    fresh.queue(event("task-started"), b"aa", event("task-finished"))
    assert [part async for part in provider.read_aloud("问题")] == [b"aa"]
    assert socket.closed and not socket.sent and fresh.closed


async def test_tts_preconnect_only_handshakes_then_transfers_ownership(socket, caplog):
    caplog.set_level(logging.INFO, logger=qwen.__name__)
    provider = qwen.QwenStream("test-only")
    await provider.preconnect()
    with pytest.raises(qwen.SpeechStreamError):
        await provider.preconnect()
    assert socket.opens == 1 and not socket.sent and not socket.closed
    assert not caplog.records

    socket.queue(event("task-started"), b"aa", event("task-finished"))
    playback = provider.read_aloud("已确认的题目")
    assert await anext(playback) == b"aa"
    await provider.aclose()
    assert not socket.closed
    assert [chunk async for chunk in playback] == []
    assert socket.opens == socket.closes == 1
    assert [frame["header"]["action"] for frame in socket.sent] == [
        "run-task",
        "continue-task",
        "finish-task",
    ]
    assert socket.sent[1]["payload"]["input"] == {"text": "已确认的题目"}
    assert len(caplog.records) == 1
    stats = caplog.records[0].speech
    assert stats["preconnected"] is True and stats["preconnect_ms"] >= 0
    assert 0 <= stats["connected_ms"] <= stats["ready_ms"] <= stats["first_ms"]


async def test_unused_preconnection_is_discarded_once_without_starting_a_task(socket, caplog):
    caplog.set_level(logging.INFO, logger=qwen.__name__)
    provider = qwen.QwenStream("test-only")
    await provider.preconnect()
    await provider.aclose()
    await provider.aclose()
    with pytest.raises(qwen.SpeechStreamError):
        await anext(provider.read_aloud("过期题目"))
    assert socket.opens == socket.closes == 1
    assert not socket.sent and not caplog.records


async def test_preconnected_tts_does_not_retry_failed_start(socket):
    provider = qwen.QwenStream("test-only")
    await provider.preconnect()
    socket.queue(OSError("lost connection"))
    with pytest.raises(qwen.SpeechStreamError):
        await anext(provider.read_aloud("题目"))
    await provider.aclose()
    assert socket.opens == socket.closes == 1
    assert [frame["header"]["action"] for frame in socket.sent] == ["run-task"]


@pytest.mark.parametrize("cancel", [True, False])
async def test_preconnect_cancellation_or_late_handshake_never_leaks(socket, monkeypatch, cancel):
    started, release = asyncio.Event(), asyncio.Event()
    connect = qwen.connect

    async def delayed(*args, **kwargs):
        started.set()
        await release.wait()
        return await connect(*args, **kwargs)

    monkeypatch.setattr(qwen, "connect", delayed)
    provider = qwen.QwenStream("test-only")
    pending = asyncio.create_task(provider.preconnect())
    await started.wait()
    with pytest.raises(qwen.SpeechStreamError):
        await provider.preconnect()
    with pytest.raises(qwen.SpeechStreamError):
        await anext(provider.read_aloud("未就绪"))
    if cancel:
        pending.cancel()
    await provider.aclose()
    release.set()
    with pytest.raises(asyncio.CancelledError if cancel else qwen.SpeechStreamError):
        await pending
    assert socket.opens == socket.closes == (0 if cancel else 1)
    assert not socket.sent


async def test_dictation_and_subsequent_questions_use_fresh_sockets(monkeypatch):
    warm, mic, next_question = Replay(), Replay(), Replay()
    sockets = iter([warm, mic, next_question])

    async def connect(*args, **kwargs):
        return next(sockets)

    monkeypatch.setattr(qwen, "connect", connect)
    provider = qwen.QwenStream("test-only")
    await provider.preconnect()
    mic.queue(event("task-started"))
    async with provider.dictation():
        assert not warm.sent
    assert mic.closed and not warm.closed
    for socket, sample in [(warm, b"aa"), (next_question, b"bb")]:
        socket.queue(event("task-started"), sample, event("task-finished"))
        assert [chunk async for chunk in provider.read_aloud("题目")] == [sample]
        assert socket.closes == 1


@pytest.mark.parametrize(
    "frames",
    [
        [b"premature audio"],
        [event("task-failed")],
        [event("task-started"), event("task-finished")],
        [event("task-started"), b"RIFF.WAV", event("task-finished")],
        [event("task-started"), b"RI", b"FF.WAV", event("task-finished")],
        [event("task-started"), b"\x00\x00\x00", event("task-finished")],
        [event("task-started"), b"audio!", OSError("closed")],
    ],
)
async def test_tts_rejects_incomplete_or_invalid_audio(socket, frames):
    socket.queue(*frames)
    with pytest.raises(qwen.SpeechStreamError):
        async for _ in qwen.QwenStream("test-only").read_aloud("朗读题目"):
            pass
    assert socket.closed


async def test_interrupting_playback_does_not_wait_for_task_finished(socket, caplog):
    caplog.set_level(logging.INFO, logger=qwen.__name__)
    socket.queue(event("task-started"), bytes(4800))
    playback = qwen.QwenStream("test-only").read_aloud("朗读题目")
    assert await anext(playback) == bytes(4800)
    await playback.aclose()
    assert socket.closed
    assert caplog.records[-1].speech["status"] == "cancelled"
    assert caplog.records[-1].speech["usage"] is None


async def test_complete_audio_releases_stalled_peer_only_after_confirmation(socket, monkeypatch):
    socket.transport = Mock()
    socket.queue(event("task-started"), b"aa", b"b", b"c")
    closing = asyncio.Event()

    async def slow_close():
        closing.set()
        await asyncio.Future()

    monkeypatch.setattr(socket, "close", slow_close)
    audio = qwen.QwenStream("test-only").read_aloud("测试")
    assert await anext(audio) == b"aa"
    assert await anext(audio) == b"bc"
    tail = asyncio.create_task(anext(audio, None))
    await asyncio.sleep(0)
    assert not tail.done() and not closing.is_set()
    socket.queue(event("task-finished"))
    assert await asyncio.wait_for(tail, timeout=0.6) is None
    assert closing.is_set()
    socket.transport.abort.assert_called_once()
    assert socket.opens == 1


async def test_interrupted_reader_releases_slot_despite_stalled_close(socket, monkeypatch):
    uid = uuid4()
    started = asyncio.Event()
    socket.transport = Mock()
    socket.queue(event("task-started"), b"aa")

    async def stalled_close():
        await asyncio.Future()

    async def disconnect():
        await started.wait()
        return {"type": "http.disconnect"}

    async def send(message):
        if message["type"] == "http.response.body":
            started.set()

    monkeypatch.setattr(socket, "close", stalled_close)
    monkeypatch.setattr(media, "_provider", lambda: qwen.QwenStream("test-only"))
    response = media.QuestionAudio(uid, "第一题")
    async with asyncio.timeout(0.6):
        await response({"type": "http"}, disconnect, send)
    socket.transport.abort.assert_called_once()
    assert [frame["header"]["action"] for frame in socket.sent].count("run-task") == 1
    with media.slots.acquire(uid, "qwen_read_aloud"):
        assert (uid, "qwen_read_aloud") in media.slots.active


async def test_cancellation_during_close_aborts_transport_and_propagates(socket, monkeypatch):
    closing = asyncio.Event()
    socket.transport = Mock()

    async def stalled_close():
        closing.set()
        await asyncio.Future()

    monkeypatch.setattr(socket, "close", stalled_close)
    provider = qwen.QwenStream("test-only")
    await provider.preconnect()
    release = asyncio.create_task(provider.aclose())
    await closing.wait()
    release.cancel()
    with pytest.raises(asyncio.CancelledError):
        await release
    socket.transport.abort.assert_called_once()
    assert not socket.sent


async def test_cancelled_receive_closes_without_retry_or_finish(socket):
    socket.queue(event("task-started"))

    async def listen():
        async with qwen.QwenStream("test-only").dictation() as stream:
            await stream.send_audio(bytes(64))
            await anext(aiter(stream))

    task = asyncio.create_task(listen())
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert socket.closed
    assert len(socket.sent) == 2


async def test_start_timeout_releases_connection(socket, monkeypatch):
    monkeypatch.setattr(qwen, "_IO_TIMEOUT", 0.01)
    with pytest.raises(qwen.SpeechStreamError):
        async with qwen.QwenStream("test-only").dictation():
            pytest.fail("A silent provider must not mark the stream ready")
    assert socket.closed


async def test_heartbeats_cannot_keep_a_finished_recording_alive(socket, monkeypatch):
    monkeypatch.setattr(qwen, "_ASR_FINISH_TIMEOUT", 0.01)
    socket.queue(
        event("task-started"),
        sentence(1, "定稿", True),
        event("result-generated", {"sentence": {"heartbeat": True}}),
        event("task-finished"),
    )
    with pytest.raises(qwen.SpeechStreamError):
        async with qwen.QwenStream("test-only").dictation() as stream:
            await stream.send_audio(bytes(32))
            await stream.finish()
            updates = aiter(stream)
            assert (await anext(updates)).confirmed == "定稿"
            await asyncio.sleep(0.02)
            await anext(updates)
    assert socket.closed


async def test_limit_tts_before_yielding_an_oversized_chunk(socket, monkeypatch):
    monkeypatch.setattr(qwen, "_MAX_TTS_BYTES", 16)
    socket.queue(event("task-started"), bytes(18))
    with pytest.raises(qwen.SpeechStreamError):
        await anext(qwen.QwenStream("test-only").read_aloud("题目"))
    assert socket.closed


@pytest.mark.parametrize("key", ["", "a\r\nInjected: b"])
def test_invalid_credentials_never_open_a_connection(key):
    with pytest.raises(qwen.SpeechStreamError):
        qwen.QwenStream(key)


async def test_cannot_mix_text_with_pcm_stream(socket):
    socket.queue(event("task-started"))
    async with qwen.QwenStream("test-only").dictation() as stream:
        with pytest.raises(qwen.SpeechStreamError):
            await stream.send_audio("{}")
        with pytest.raises(qwen.SpeechStreamError):
            await stream.finish()
    assert len(socket.sent) == 1
