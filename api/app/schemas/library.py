from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

LibraryFolder = Literal["jd", "project", "notes", "interview_exp", "audio"]
LibraryParseStatus = Literal["pending", "indexed", "completed", "failed"]
LibraryScope = Literal["private", "system", "all"]

LEGACY_FOLDER_MAP: dict[str, LibraryFolder] = {
    "project_notes": "project",
    "interview_notes": "interview_exp",
}


class LibraryDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    visibility: str = "private"
    folder: LibraryFolder
    title: str
    file_type: str
    file_size_bytes: int
    parse_status: LibraryParseStatus
    chunk_count: int
    created_at: datetime
    updated_at: datetime

    @field_validator("folder", mode="before")
    @classmethod
    def normalize_legacy_folder(cls, value: object) -> object:
        if isinstance(value, str):
            return LEGACY_FOLDER_MAP.get(value, value)
        return value


class LibrarySearchHit(BaseModel):
    """Zero-based character offsets, with an exclusive end in the returned excerpt."""

    field: Literal["title", "heading", "content"]
    excerpt: str
    start: int
    end: int
    chunk_id: UUID | None = None
    chunk_index: int | None = None
    heading_path: str | None = None


class LibraryListItem(LibraryDocumentResponse):
    match: LibrarySearchHit | None = None


class LibraryChunkResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    document_id: UUID
    id: UUID
    chunk_index: int
    heading_path: str | None
    content: str


class LibraryDocumentListResponse(BaseModel):
    items: list[LibraryListItem]
    total: int
    page: int
    page_size: int
    folder_counts: dict[str, int] | None = None


class LibraryDocumentUploadResponse(BaseModel):
    document: LibraryDocumentResponse
    job_id: UUID


class LibraryDocumentPreviewResponse(BaseModel):
    document: LibraryDocumentResponse
    content: str = Field(max_length=120_000)
    chunks: int
