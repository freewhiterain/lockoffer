from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.models import LibraryChunk, LibraryDocument, User

DOCUMENTS = "/api/v1/library/documents"


async def _account(client, label: str):
    email = f"{label}@example.com"
    account = await client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "ExamplePass2026", "name": label},
    )
    assert account.status_code == 201
    return {"Authorization": f"Bearer {account.json()['data']['access_token']}"}


@pytest.fixture
async def catalog(client, db_session):
    owner = await _account(client, "reader")
    other = await _account(client, "other")
    user_id = await db_session.scalar(select(User.id).where(User.name == "reader"))
    assert user_id is not None
    for visibility, title, folder, text in (
        ("private", "事务.md", "project_notes", "前文" * 100 + "幂等键 Kafka_1 98%"),
        ("private", "幂等键.md", "notes", "投递语义 KafkaX1"),
        ("system", "公开资料.md", "notes", "幂等键 KafkaZ1"),
    ):
        doc = LibraryDocument(
            user_id=user_id if visibility == "private" else None,
            folder=folder,
            visibility=visibility,
            title=title,
            file_type="md",
            file_url=title,
            file_size_bytes=len(text.encode()),
            parse_status="indexed",
            chunk_count=2,
        )
        db_session.add(doc)
        await db_session.flush()
        for index in (0, 1):
            db_session.add(
                LibraryChunk(
                    document_id=doc.id,
                    user_id=doc.user_id,
                    visibility=visibility,
                    chunk_index=index,
                    heading_path="项目 > 重试策略",
                    content=text,
                    embedding=[0.0] * 1024,
                    tsv=func.to_tsvector("simple", text),
                )
            )
    await db_session.commit()
    return owner, other


async def _results(client, headers, q: str, **params):
    response = await client.get(DOCUMENTS, params={"q": q, **params}, headers=headers)
    assert response.status_code == 200, response.text
    return response.json()["data"]


async def test_search_ranks_titles_deduplicates_chunks_and_counts_documents(client, catalog):
    owner, other = catalog
    results = await _results(client, owner, "幂等键", page_size=1)
    assert results["total"] == 2
    assert results["folder_counts"] == {"project": 1, "notes": 1}
    assert results["items"][0]["match"]["field"] == "title"
    second = await _results(client, owner, "幂等键", page_size=1, page=2)
    assert second["items"][0]["match"]["field"] == "content"
    assert second["items"][0]["match"]["chunk_index"] == 0
    filtered = await _results(client, owner, "幂等键", folder="project")
    assert filtered["total"] == 1
    assert filtered["items"] == second["items"]
    assert filtered["folder_counts"] == results["folder_counts"]
    assert (await _results(client, owner, "幂等键", scope="all"))["total"] == 3
    assert (await _results(client, owner, "幂等键", scope="system"))["total"] == 1
    assert (await _results(client, other, "幂等键", scope="all"))["total"] == 1
    assert (await _results(client, other, "幂等键"))["total"] == 0
    assert (await _results(client, owner, "幂等键", parse_status="pending"))["total"] == 0


async def test_literal_search_and_exact_chunk_navigation(client, catalog):
    owner, other = catalog
    results = await _results(client, owner, " kafka_1 ", scope="all")
    assert results["total"] == 1
    assert (await _results(client, owner, "%", scope="all"))["total"] == 1
    item = results["items"][0]
    hit = item["match"]
    assert hit["field"] == "content"
    assert hit["excerpt"][hit["start"] : hit["end"]] == "Kafka_1"
    assert len(hit["excerpt"]) < 120
    route = f"{DOCUMENTS}/{item['id']}/chunks/{hit['chunk_id']}"
    opened = await client.get(route, headers=owner)
    assert opened.status_code == 200
    chunk = opened.json()["data"]
    assert hit["excerpt"] in chunk["content"]
    assert chunk["heading_path"] == "项目 > 重试策略"
    assert chunk["id"] == hit["chunk_id"]
    assert "embedding" not in chunk
    assert (await client.get(route, headers=other)).status_code == 404

    public = await _results(client, other, "重试", scope="system")
    public_item = public["items"][0]
    public_hit = public_item["match"]
    assert public_hit["field"] == "heading"
    assert public_hit["excerpt"][public_hit["start"] : public_hit["end"]] == "重试"
    assert UUID(public_hit["chunk_id"]) != UUID(hit["chunk_id"])
    wrong_parent = f"{DOCUMENTS}/{public_item['id']}/chunks/{hit['chunk_id']}"
    assert (await client.get(wrong_parent, headers=owner)).status_code == 404
    direct = f"{DOCUMENTS}/{public_item['id']}/chunks/{public_hit['chunk_id']}"
    assert (await client.get(direct, headers=other)).status_code == 200
