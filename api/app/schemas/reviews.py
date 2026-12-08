from uuid import UUID

from pydantic import BaseModel


class AudioReviewUploadResponse(BaseModel):
    session_id: UUID
    job_id: UUID
