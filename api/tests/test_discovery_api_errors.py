"""Check failed searches and rejected mutations at the HTTP boundary."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import create_token
from app.models import QuestionCandidate, QuestionReview, User
from app.providers.embedding import MockEmbeddingProvider
from app.providers.question_search import QuestionSearch, fingerprint
from app.services.interview_engine import discovery, question_bank

BANK = "/api/v1/interviews/question-bank"
CANDIDATES = f"{BANK}/candidates"
ROLE = "游戏策划"


@pytest.fixture(autouse=True)
async def owner(client, db_session):
    user = User(email="search@example.org", name="练习者", password_hash="unused")
    db_session.add(user)
    await db_session.flush()
    token = create_token(str(user.id), token_type="access")
    client.headers["Authorization"] = f"Bearer {token}"
    return user


def _assert_error(response, status, code):
    assert response.status_code == status, response.text
    body = response.json()
    assert body["code"] == code and body["message"]
    assert body["request_id"] == response.headers["X-Request-ID"]
    assert body["data"] is None


@pytest.mark.parametrize(
    "params",
    [{"page": 0}, {"page": 1_000_001}, {"page_size": 101}, {"difficulty_level": 4}],
)
async def test_bad_bank_filters_are_rejected_before_embedding(client, monkeypatch, params):
    def unexpected_embedding():
        pytest.fail("invalid pagination and difficulty must not invoke the embedding service")

    monkeypatch.setattr(question_bank, "create_embedding_provider", unexpected_embedding)
    response = await client.get(BANK, params={"q": "缓存", **params})
    _assert_error(response, 400, 40001)


@pytest.mark.parametrize("failure", ["timeout", "empty"])
async def test_broken_embeddings_do_not_prevent_unfiltered_browsing(client, monkeypatch, failure):
    class BrokenEmbedding:
        async def embed(self, texts):
            if failure == "timeout":
                raise httpx.ReadTimeout("internal upstream diagnostic")
            return []

    monkeypatch.setattr(question_bank, "create_embedding_provider", BrokenEmbedding)
    response = await client.get(BANK, params={"q": "缓存"})
    _assert_error(response, 503, 50301)
    assert "internal upstream diagnostic" not in response.text
    browse = await client.get(BANK)
    assert browse.status_code == 200
    assert browse.json()["data"]["items"] == []


@pytest.mark.parametrize("overrides", [{"allow_web": "true"}, {"limit": 11}, {"role_title": " "}])
async def test_invalid_search_request_never_reaches_web(client, db_session, monkeypatch, overrides):
    async def unexpected_search(self, keyword):
        pytest.fail("invalid requests must not reach the search service")

    monkeypatch.setattr(get_settings(), "question_search_url", "https://search.example.org")
    monkeypatch.setattr(QuestionSearch, "search", unexpected_search)
    response = await client.post(
        f"{BANK}/discover", json={"role_title": ROLE, "allow_web": True, **overrides}
    )
    _assert_error(response, 400, 40001)
    assert await db_session.scalar(select(QuestionCandidate.id)) is None


def _candidate(owner, question, feedback):
    return QuestionCandidate(
        user_id=owner.id,
        role_key=ROLE,
        fingerprint=fingerprint(question),
        question_text=question,
        source_title="策划练习",
        source_url="https://example.org/questions",
        fetched_at=datetime.now(UTC) - timedelta(days=8),
        feedback=feedback,
    )


async def test_unresponsive_engines_keep_local_and_useful_only(
    client, db_session, owner, monkeypatch
):
    await question_bank.upsert_question_bank_items(
        db_session,
        [{"question_text": "游戏策划如何分析数据库的索引失效？", "topic_key": "mysql.index"}],
        embedding_provider=MockEmbeddingProvider(),
    )
    saved = _candidate(owner, "如何衡量玩家的留存率？", "useful")
    ignored = _candidate(owner, "如何评估关卡难度？", "irrelevant")
    expired = _candidate(owner, "如何设计游戏引导？", None)
    db_session.add_all([saved, ignored, expired])
    await db_session.commit()
    previous_fetch = saved.fetched_at

    async def no_engines(request):
        return httpx.Response(200, json={"results": [], "unresponsive_engines": [["x", "timeout"]]})

    monkeypatch.setattr(get_settings(), "question_search_url", "https://search.example.org")
    monkeypatch.setattr(
        discovery,
        "QuestionSearch",
        lambda url: QuestionSearch(url, transport=httpx.MockTransport(no_engines)),
    )
    response = await client.post(f"{BANK}/discover", json={"role_title": ROLE, "allow_web": True})
    assert response.status_code == 200
    data = response.json()["data"]
    assert data["web_status"] == "unavailable"
    local, cached = data["items"]
    assert local["source_type"] == "question_bank"
    assert cached["source_id"] == str(saved.id) and cached["feedback"] == "useful"
    await db_session.refresh(saved)
    assert saved.fetched_at == previous_fetch


async def test_rejected_feedback_and_reviewed_contribution_preserve_private_vote(
    client, db_session, owner
):
    row = _candidate(owner, "如何评估版本更新后的玩家流失？", "useful")
    review = QuestionReview(
        fingerprint=row.fingerprint, decision="reject", reason="题干不完整", signals={}
    )
    db_session.add_all([row, review])
    await db_session.commit()
    url = f"{CANDIDATES}/{row.id}"
    invalid = await client.put(f"{url}/feedback", json={"feedback": None, "shared": True})
    _assert_error(invalid, 400, 40001)
    rejected = await client.put(f"{url}/contribution", json={"enabled": True})
    _assert_error(rejected, 409, 40901)
    await db_session.refresh(row)
    assert row.feedback == "useful" and row.shared_at is None
    inventory = await client.get(CANDIDATES, params={"shared_only": True})
    assert inventory.json()["data"]["total"] == 0
