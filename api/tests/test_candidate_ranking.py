from uuid import uuid4

import pytest

from app.core.config import get_settings
from app.providers.question_search import QuestionSearch, WebQuestion
from app.schemas.question_search import DiscoveredItem
from app.services.interview_engine.candidate_ranking import rank_web_candidates

BASE = "/api/v1/interviews/question-bank"


def item(question, title="面试记录"):
    return DiscoveredItem(source_type="web", source_id=uuid4(), title=title, question_text=question)


@pytest.mark.parametrize(
    ("role", "specific", "other"),
    [
        ("java开发", "Java 的泛型有哪些限制？", "JavaScript 的原型链如何实现？"),
        ("c++", "C++ 里什么时候使用引用？", "如何优化 C 语言的内存分配？"),
        ("内容运营", "如何衡量内容的传播效果？", "你最喜欢的内容是什么？"),
        ("视觉设计", "视觉设计师的核心能力是什么？", "什么是职业倦怠？"),
        ("pm", "产品经理的核心能力是什么？", "哪些经历让你印象深刻？"),
        ("后端", "后端如何与产品经理协作？", "后端产品经理的岗位职责是什么？"),
    ],
)
def test_question_outweighs_source_title(role, specific, other):
    weaker, stronger = item(other, f"{role}面试题"), item(specific)
    assert rank_web_candidates(role, [weaker, stronger]) == [stronger, weaker]


def test_ties_keep_store_order_and_do_not_change_the_original_display():
    first, second = item("怎样确认抽样有效？"), item("什么是分层抽样？")
    direct = item("如何设计质量管理流程？")
    pinned = item("请简单做个自我介绍？")
    pinned.feedback = "useful"
    original = [first, second, direct, pinned]
    assert rank_web_candidates("质量管理", original) == [pinned, direct, first, second]
    assert original == [first, second, direct, pinned]


async def test_rank_before_limit_on_search_and_cache_with_feedback(client, api_user, monkeypatch):
    direct = "如何设计工业视觉系统的标定流程？"
    practical = "传感器的同步机制有哪些？"
    generic = "如何比较两种算法的优缺点？"
    opener = "你最近一次离职的原因是什么？"
    mismatch = "工业视觉行业的产品经理需要具备哪些技能？"
    questions = [mismatch, opener, generic, practical, direct]
    searches = []

    async def search(self, keyword):
        searches.append(keyword)
        return [
            WebQuestion(question, "工业视觉面试题", f"https://example.org/{index}")
            for index, question in enumerate(questions)
        ]

    monkeypatch.setattr(get_settings(), "question_search_url", "https://search.example.org")
    monkeypatch.setattr(QuestionSearch, "search", search)

    async def discover(limit):
        body = {"role_title": "高级工业视觉工程师", "allow_web": True, "limit": limit}
        response = await client.post(f"{BASE}/discover", json=body)
        assert response.status_code == 200
        return response.json()["data"]

    first = await discover(1)
    assert first["web_status"] == "searched"
    assert first["items"][0]["question_text"] == direct
    cached = await discover(5)
    assert cached["web_status"] == "cached"
    items = cached["items"]
    assert [item["question_text"] for item in items[:3]] == [direct, practical, generic]
    assert {item["question_text"] for item in items} == set(questions)
    assert first["items"] == items[:1]

    pinned = items[-1]
    url = f"{BASE}/candidates/{pinned['source_id']}/feedback"
    assert (await client.put(url, json={"feedback": "useful"})).status_code == 200
    assert (await discover(1))["items"][0]["source_id"] == pinned["source_id"]
    assert (await client.put(url, json={"feedback": None})).status_code == 200
    assert (await discover(5))["items"] == items
    assert searches == ["工业视觉"]
