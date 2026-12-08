from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

LibraryFolder = Literal["jd", "project", "notes", "interview_exp", "audio"]
LibraryParseStatus = Literal["pending", "indexed", "completed", "failed"]


class LibraryDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    folder: LibraryFolder
    title: str
    file_type: str
    file_size_bytes: int
    parse_status: LibraryParseStatus
    chunk_count: int
    created_at: datetime
    updated_at: datetime


class LibraryDocumentListResponse(BaseModel):
    items: list[LibraryDocumentResponse]
    total: int
    page: int
    page_size: int


class LibraryDocumentUploadResponse(BaseModel):
    document: LibraryDocumentResponse
    job_id: UUID


class LibraryDocumentPreviewResponse(BaseModel):
    document: LibraryDocumentResponse
    content: str = Field(max_length=120_000)
    chunks: int
