from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

LibraryFolder = Literal["jd", "project", "notes", "interview_exp", "audio"]
LibraryParseStatus = Literal["pending", "indexed", "completed", "failed"]

_LEGACY_FOLDER_MAP: dict[str, LibraryFolder] = {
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
            return _LEGACY_FOLDER_MAP.get(value, value)
        return value


class LibraryDocumentListResponse(BaseModel):
    items: list[LibraryDocumentResponse]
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
