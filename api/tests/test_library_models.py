from uuid import UUID

from pgvector.sqlalchemy import Vector
from sqlalchemy import BigInteger, DateTime, Integer, String, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

from app.models import (
    Application,
    AsyncJob,
    Base,
    ChatMessage,
    ChatThread,
    InterviewSchedule,
    InterviewSession,
    InterviewTurn,
    JobDescription,
    KnowledgeEdge,
    KnowledgeState,
    LibraryChunk,
    LibraryDocument,
    MemoryIssue,
    MemoryObservation,
    MemorySource,
    Offer,
    QuestionBankItem,
    QuestionCandidate,
    QuestionReview,
    Resume,
    ResumeAiSuggestion,
    ResumeRevision,
    SprintPack,
    User,
)


def _assert_common_columns(model) -> None:
    table = model.__table__
    assert table.c.id.primary_key is True
    assert isinstance(table.c.id.type, Uuid)
    generated_id = table.c.id.default.arg(None)
    assert isinstance(generated_id, UUID)
    assert generated_id.version == 4
    for name in ("created_at", "updated_at"):
        column = table.c[name]
        assert isinstance(column.type, DateTime)
        assert column.type.timezone is True
        assert column.nullable is False
        assert column.server_default is not None


def _assert_foreign_key(column, target: str, ondelete: str | None = None) -> None:
    assert len(column.foreign_keys) == 1
    foreign_key = next(iter(column.foreign_keys))
    assert foreign_key.target_fullname == target
    assert foreign_key.ondelete == ondelete


def test_library_documents_match_documented_fields_and_defaults() -> None:
    table = LibraryDocument.__table__
    assert set(table.c.keys()) == {
        "id",
        "user_id",
        "visibility",
        "folder",
        "title",
        "file_type",
        "file_url",
        "file_size_bytes",
        "parse_status",
        "chunk_count",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(LibraryDocument)
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    assert isinstance(table.c.folder.type, String)
    assert table.c.folder.type.length == 40
    assert isinstance(table.c.title.type, String)
    assert table.c.title.type.length == 255
    assert isinstance(table.c.file_type.type, String)
    assert table.c.file_type.type.length == 40
    assert isinstance(table.c.file_url.type, Text)
    assert isinstance(table.c.file_size_bytes.type, BigInteger)
    assert table.c.parse_status.type.length == 20
    assert table.c.parse_status.server_default.arg.text == "'pending'"
    assert isinstance(table.c.chunk_count.type, Integer)
    assert table.c.chunk_count.server_default.arg.text == "0"


def test_library_chunks_have_vector_dimension_full_text_and_hnsw_index() -> None:
    table = LibraryChunk.__table__
    assert set(table.c.keys()) == {
        "id",
        "document_id",
        "user_id",
        "visibility",
        "chunk_index",
        "heading_path",
        "content",
        "embedding",
        "tsv",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(LibraryChunk)
    _assert_foreign_key(table.c.document_id, "library_documents.id", "CASCADE")
    assert table.c.user_id.index is True
    _assert_foreign_key(table.c.user_id, "users.id")
    assert isinstance(table.c.chunk_index.type, Integer)
    assert isinstance(table.c.heading_path.type, Text)
    assert table.c.heading_path.nullable is True
    assert isinstance(table.c.content.type, Text)
    assert table.c.content.nullable is False
    assert isinstance(table.c.embedding.type, Vector)
    assert table.c.embedding.type.dim == 1024
    assert table.c.embedding.nullable is False
    assert isinstance(table.c.tsv.type, TSVECTOR)
    assert table.c.tsv.nullable is False

    index = next(index for index in table.indexes if index.name == "idx_chunks_embedding")
    assert index.dialect_options["postgresql"]["using"] == "hnsw"
    assert index.dialect_options["postgresql"]["ops"]["embedding"] == "vector_cosine_ops"


def test_chat_threads_and_messages_match_documented_links() -> None:
    threads = ChatThread.__table__
    assert set(threads.c.keys()) == {
        "id",
        "user_id",
        "title",
        "context_application_id",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(ChatThread)
    assert threads.c.user_id.index is True
    _assert_foreign_key(threads.c.user_id, "users.id")
    assert threads.c.title.type.length == 255
    assert threads.c.context_application_id.nullable is True
    _assert_foreign_key(threads.c.context_application_id, "applications.id", "SET NULL")

    messages = ChatMessage.__table__
    assert set(messages.c.keys()) == {
        "id",
        "thread_id",
        "role",
        "reply_kind",
        "content",
        "referenced_doc_ids",
        "citations_json",
        "context_sources",
        "created_at",
        "updated_at",
    }
    _assert_common_columns(ChatMessage)
    _assert_foreign_key(messages.c.thread_id, "chat_threads.id", "CASCADE")
    assert messages.c.role.type.length == 20
    assert messages.c.role.nullable is False
    assert messages.c.reply_kind.nullable is True
    assert messages.c.reply_kind.type.length == 24
    assert isinstance(messages.c.content.type, Text)
    assert isinstance(messages.c.referenced_doc_ids.type, JSONB)
    assert isinstance(messages.c.citations_json.type, JSONB)
    assert isinstance(messages.c.context_sources.type, JSONB)
    assert messages.c.context_sources.nullable is True


def test_offer_storage_keeps_details_separate_from_user_weights() -> None:
    _assert_common_columns(Offer)
    columns = Offer.__table__.c
    assert set(columns.keys()) == {
        "id",
        "user_id",
        "application_id",
        "details",
        "created_at",
        "updated_at",
    }
    assert columns.user_id.index and not columns.user_id.nullable
    _assert_foreign_key(columns.user_id, "users.id", "CASCADE")
    assert columns.application_id.index and columns.application_id.nullable
    _assert_foreign_key(columns.application_id, "applications.id", "SET NULL")
    assert isinstance(columns.details.type, JSONB) and not columns.details.nullable
    weights = User.__table__.c.offer_weights
    assert isinstance(weights.type, JSONB) and not weights.nullable
    assert weights.default.arg(None) == {}
    assert weights.server_default.arg.text == "'{}'::jsonb"


def test_all_tables_share_one_migration_metadata() -> None:
    models = (
        User,
        Offer,
        AsyncJob,
        Resume,
        ResumeRevision,
        ResumeAiSuggestion,
        JobDescription,
        Application,
        InterviewSchedule,
        MemorySource,
        MemoryObservation,
        KnowledgeState,
        KnowledgeEdge,
        MemoryIssue,
        InterviewSession,
        InterviewTurn,
        SprintPack,
        LibraryDocument,
        LibraryChunk,
        ChatThread,
        ChatMessage,
        QuestionBankItem,
        QuestionCandidate,
        QuestionReview,
    )
    expected_tables = {
        "users",
        "offers",
        "async_jobs",
        "resumes",
        "resume_revisions",
        "resume_ai_suggestions",
        "job_descriptions",
        "applications",
        "interview_schedules",
        "memory_sources",
        "memory_observations",
        "knowledge_states",
        "knowledge_edges",
        "memory_issues",
        "interview_sessions",
        "interview_turns",
        "sprint_packs",
        "library_documents",
        "library_chunks",
        "chat_threads",
        "chat_messages",
        "question_bank",
        "question_candidates",
        "question_reviews",
    }
    assert len(models) == 24
    review = QuestionReview.__table__.c
    assert review.fingerprint.unique and review.published_fingerprint.unique
    _assert_foreign_key(review.bank_question_id, "question_bank.id")
    assert "user_id" not in review and "source_url" not in review
    assert set(Base.metadata.tables) == expected_tables
    assert {model.__tablename__ for model in models} == expected_tables
    assert all(model.metadata is Base.metadata for model in models)
