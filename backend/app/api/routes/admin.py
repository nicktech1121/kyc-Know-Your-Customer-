import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session, selectinload

from app.api.deps.auth import require_admin
from app.core.database import get_db
from app.models.kyc import KycDocument, KycStatus, KycSubmission, User
from app.schemas.kyc import KycSubmissionResponse
from app.services.notification_service import notification_service
from app.services.storage import storage_service

router = APIRouter(prefix="/admin/kyc", tags=["admin"])


class AdminDecisionRequest(BaseModel):
    decision: KycStatus = Field(..., description="approved ou rejected")
    review_notes: str | None = Field(default=None, max_length=2000)
    purge_documents: bool = Field(
        default=False,
        description="Supprime les fichiers d'identité du stockage après décision (RGPD)",
    )


@router.get("/submissions", response_model=list[KycSubmissionResponse])
def list_all_submissions(
    status_filter: KycStatus | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    query = db.query(KycSubmission).options(selectinload(KycSubmission.documents))
    if status_filter is not None:
        query = query.filter(KycSubmission.status == status_filter)
    return (
        query.order_by(KycSubmission.created_at.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )


@router.get("/documents/{document_id}/content")
def download_document_for_review(
    document_id: uuid.UUID,
    _: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    doc = db.query(KycDocument).filter(KycDocument.id == document_id).first()
    if not doc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document introuvable.",
        )

    try:
        content = storage_service.read_document_bytes(doc.storage_key, doc.is_encrypted)
    except FileNotFoundError:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Fichier physique introuvable (peut-être déjà purgé).",
        )

    return Response(content=content, media_type=doc.mime_type)


@router.post("/submissions/{submission_id}/decision", response_model=KycSubmissionResponse)
def decide_submission(
    submission_id: uuid.UUID,
    payload: AdminDecisionRequest,
    admin_user: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if payload.decision not in {KycStatus.APPROVED, KycStatus.REJECTED}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="La décision admin doit être 'approved' ou 'rejected'.",
        )

    submission = (
        db.query(KycSubmission)
        .options(selectinload(KycSubmission.documents), selectinload(KycSubmission.user))
        .filter(KycSubmission.id == submission_id)
        .first()
    )
    if not submission:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Soumission KYC introuvable.",
        )

    submission.status = payload.decision
    audit_prefix = f"[Décision par {admin_user.email}]"
    submission.review_notes = (
        f"{audit_prefix} {payload.review_notes}" if payload.review_notes else audit_prefix
    )[:2000]

    if payload.purge_documents:
        for doc in list(submission.documents):
            storage_service.delete_document(doc.storage_key)
            db.delete(doc)

    db.commit()
    db.refresh(submission)

    if submission.user:
        notification_service.send_kyc_status_email(
            recipient_email=submission.user.email,
            full_name=submission.user.full_name,
            status=submission.status,
            review_notes=payload.review_notes,
        )

    return submission
