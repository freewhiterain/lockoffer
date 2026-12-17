from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.models import ChatMessage, ChatThread


@pytest.fixture
async def history(api_user, db_session):
    thread = ChatThread(user_id=api_user.id, title="面试练习")
    db_session.add(thread)
    await db_session.commit()
    return thread.id, f"/api/v1/chat/threads/{thread.id}/messages"


async def test_latest_500_messages_remain_visible_and_earlier_messages_are_reachable(
    client, history, db_session
):
    thread_id, url = history
    start = datetime.now(UTC)
    # IDs increase within each timestamp but the most recent message has the lowest ID.
    messages = [
        ChatMessage(
            id=UUID(int=i + 2 if i < 500 else 1),
            thread_id=thread_id,
            role="user",
            content=str(i),
            created_at=start + timedelta(seconds=i // 4),
        )
        for i in range(501)
    ]
    db_session.add_all(reversed(messages))
    await db_session.commit()
    page = (await client.get(url)).json()["data"]
    assert [m["content"] for m in page["items"]] == [str(i) for i in range(1, 501)]
    assert page["next_before_id"] == str(messages[1].id)

    newest = (await client.get(url, params={"limit": 2})).json()["data"]
    assert [m["content"] for m in newest["items"]] == ["499", "500"]
    previous = await client.get(url, params={"limit": 2, "before_id": newest["next_before_id"]})
    assert [m["content"] for m in previous.json()["data"]["items"]] == ["497", "498"]

    db_session.add(
        ChatMessage(
            thread_id=thread_id, role="user", content="new", created_at=start + timedelta(days=1)
        )
    )
    await db_session.commit()
    older = await client.get(url, params={"before_id": page["next_before_id"], "limit": 1})
    data = older.json()["data"]
    assert [m["content"] for m in data["items"]] == ["0"]
    assert data["next_before_id"] is None


async def test_chat_history_cursor_is_scoped_to_its_thread(client, api_user, history, db_session):
    _, url = history
    other = ChatThread(user_id=api_user.id, title="另一条对话")
    db_session.add(other)
    await db_session.flush()
    message = ChatMessage(thread_id=other.id, role="user", content="另一条消息")
    db_session.add(message)
    await db_session.commit()
    for cursor in (message.id, uuid4()):
        response = await client.get(url, params={"before_id": str(cursor)})
        assert (response.status_code, response.json()["code"]) == (404, 40401)
    for params in ({"limit": 0}, {"limit": 501}, {"before_id": "invalid"}):
        assert (await client.get(url, params=params)).status_code == 400
    assert (await client.get(url)).json()["data"] == {"items": [], "next_before_id": None}
