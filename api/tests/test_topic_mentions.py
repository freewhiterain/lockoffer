import pytest

from app.models import MemorySource, Resume
from app.services.interview_engine.audio_assessment import _guess_topic
from app.services.interview_engine.sessions import _resume_candidates
from app.services.memory_engine.observer import _rule_based_candidates
from app.services.memory_engine.taxonomy import normalize_topic


def claims(text):
    source = MemorySource(source_type="resume_claim", content_text=text)
    return {row.topic_key: row.quote for row in _rule_based_candidates(source)}


@pytest.mark.parametrize(
    ("term", "key"),
    [
        ("负责 Backend 开发", None),
        ("Stack 和 Backpack", None),
        ("使用 Webpack 打包", "fe.engineering"),
        ("React 前端开发", None),
        ("使用 ReAct 编排", "agent.architecture"),
        ("消息 ACK 机制", "kafka.reliability"),
        ("消息ACK机制", "kafka.reliability"),
        ("Redis持久化", "redis.persistence"),
        ("使用 Tree-Shaking 优化", None),
        ("调试 Reactor", "os.io_multiplexing"),
    ],
)
def test_boundaries_in_role_and_recording(term, key):
    topic = normalize_topic(term)
    assert (topic.topic_key if topic else None) == key
    assert _guess_topic(term) == key


def test_no_embedded_acronyms_in_resume_or_memory():
    text = "负责 Backend 开发，使用 React 和 Webpack。"
    assert set(claims(text)) == {"fe.engineering"}
    doc = Resume(content_json={"projects": [{"id": "p", "name": text}]})
    assert not _resume_candidates(doc, "backend")
    assert not _resume_candidates(doc, "algorithm")
    assert [c["topic_key"] for c in _resume_candidates(doc, "frontend")] == ["fe.engineering"]


def test_quote_is_local_to_real_match_even_after_long_text():
    text = "Backend " + "应用服务。" * 600 + "队列 ACK 机制和 Redis持久化。"
    evidence = claims(text)
    assert "ACK" in evidence["kafka.reliability"]
    assert "Redis持久化" in evidence["redis.persistence"]
    assert all(quote in text for quote in evidence.values())
