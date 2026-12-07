import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models.kyc import DocumentType, KycStatus


class KycDocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    submission_id: uuid.UUID
    doc_type: DocumentType
    storage_key: str
    mime_type: str
    sha256_hash: str | None
    is_encrypted: bool
    created_at: datetime


class KycSubmissionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    status: KycStatus
    confidence_score: float | None
    review_notes: str | None
    created_at: datetime
    updated_at: datetime
    documents: list[KycDocumentResponse] = []
    liveness_score: float | None = None
    extracted_data: dict | None = None


class KycStatusUpdateRequest(BaseModel):
    status: KycStatus
    review_notes: str | None = Field(default=None, max_length=2000)
