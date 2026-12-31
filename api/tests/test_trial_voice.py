import io
import wave
from types import SimpleNamespace
from uuid import uuid4

import pytest

from app import budget, trial_api, trial_voice
from app.models import InterviewSession


@pytest.fixture
def trial(monkeypatch, tmp_path):
    monkeypatch.setenv("GUARD_DIR", str(tmp_path))
    monkeypatch.setenv("GUARD_PUBLIC_AI", "1")
    monkeypatch.setenv("GUARD_TEXT_KEY", "test")
    monkeypatch.setenv("GUARD_ENDPOINT", "https://test.invalid/v1")
    monkeypatch.setenv("GUARD_TARIFF_JSON", '{"demo":[10000,200,1000,2000]}')
    monkeypatch.setenv("GUARD_ASR_KEY", "fake-asr")
    monkeypatch.setenv("GUARD_ASR_MICRO_PER_SECOND", "100")
    budget.initialize()


def grant(uid):
    issue = trial_api.issue("owner", trial_api.Issue(site="lockoffer"))
    trial_api.redeem(str(uid), issue["code"])


def test_seconds_and_money_are_atomic(trial):
    uid = str(uuid4())
    grant(uid)
    ticket = budget.lookup(uid, "session")
    for _ in range(15):
        budget.settle(budget.reserve(ticket, 12000, seconds=120), 12000)
    assert trial_voice.remaining(uid) == 0
    with pytest.raises(budget.Unavailable):
        budget.reserve(ticket, 100, seconds=1)
    with budget.transaction() as (db, _):
        assert db.execute("SELECT SUM(amount) FROM charges").fetchone()[0] == 180000


async def test_dictation_endpoint_is_owned_metered_and_revocable(
    client, api_user, db_session, trial, monkeypatch
):
    session = InterviewSession(user_id=api_user.id, session_kind="mock_interview", status="active")
    db_session.add(session)
    await db_session.commit()
    url = f"/api/v1/interviews/sessions/{session.id}/trial-transcribe"
    headers = {"Content-Type": "application/octet-stream"}

    async def post(audio, path=url):
        return await client.post(path, content=audio, headers=headers)

    calls = []

    async def fake(self, audio, **kwargs):
        calls.append(True)
        with wave.open(io.BytesIO(audio)) as wav:
            assert wav.getnchannels() == 1 and wav.getframerate() == 16000
            assert wav.getnframes() == 16001
        return [SimpleNamespace(text="示例")]

    monkeypatch.setattr(trial_voice.DashScopeFileSpeechProvider, "transcribe", fake)
    assert (await post(bytes(32002))).status_code == 403
    grant(api_user.id)
    assert (await post(bytes(32002), url.replace(str(session.id), str(uuid4())))).status_code == 404
    assert (await post(bytes(32001))).status_code == 400
    assert (await post(bytes(120 * 32000 + 2))).status_code == 413
    assert not calls
    resp = await post(bytes(32002))
    assert resp.json()["data"] == {"text": "示例", "seconds": 2}
    info = await client.get("/api/v1/settings/speech")
    assert info.json()["data"]["trial_seconds"] == 1798
    assert "fake-asr" not in info.text
    with budget.transaction() as (db, _):
        assert db.execute("SELECT SUM(amount) FROM charges").fetchone()[0] == 200
        db.execute("UPDATE tickets SET revoked=1")
    assert (await post(bytes(32002))).status_code == 403
    assert len(calls) == 1
