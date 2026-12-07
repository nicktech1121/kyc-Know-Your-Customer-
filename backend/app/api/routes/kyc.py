import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy.orm import Session, selectinload

from app.api.deps.auth import get_current_user
from app.core.database import get_db
from app.models.kyc import DocumentType, KycDocument, KycStatus, KycSubmission, User, UserRole
from app.schemas.kyc import KycDocumentResponse, KycStatusUpdateRequest, KycSubmissionResponse
from app.services.kyc_pipeline import process_kyc_submission_task
from app.services.storage import storage_service

router = APIRouter(prefix="/kyc", tags=["kyc"])

ALLOWED_STATUS_TRANSITIONS: dict[KycStatus, set[KycStatus]] = {
    KycStatus.PENDING: {KycStatus.PROCESSING, KycStatus.REJECTED},
    KycStatus.PROCESSING: {KycStatus.UNDER_REVIEW, KycStatus.APPROVED, KycStatus.REJECTED},
    KycStatus.UNDER_REVIEW: {KycStatus.APPROVED, KycStatus.REJECTED, KycStatus.PENDING},
    KycStatus.APPROVED: set(),
    KycStatus.REJECTED: {KycStatus.PENDING},
}


def _get_submission_or_404(
    submission_id: uuid.UUID,
    current_user: User,
    db: Session,
) -> KycSubmission:
    submission = (
        db.query(KycSubmission)
        .options(selectinload(KycSubmission.documents))
        .filter(KycSubmission.id == submission_id)
        .first()
    )
    if not submission:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Soumission KYC introuvable.",
        )

    if submission.user_id != current_user.id and current_user.role != UserRole.ADMIN:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Accès interdit à cette soumission KYC.",
        )

    return submission


@router.post(
    "/submissions",
    response_model=KycSubmissionResponse,
    status_code=status.HTTP_201_CREATED,
)
def create_submission(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    existing_active = (
        db.query(KycSubmission)
        .options(selectinload(KycSubmission.documents))
        .filter(
            KycSubmission.user_id == current_user.id,
            KycSubmission.status.in_(
                [KycStatus.PENDING, KycStatus.PROCESSING, KycStatus.UNDER_REVIEW]
            ),
        )
        .order_by(KycSubmission.created_at.desc())
        .first()
    )
    if existing_active:
        return existing_active

    submission = KycSubmission(
        user_id=current_user.id,
        status=KycStatus.PENDING,
    )
    db.add(submission)
    db.commit()
    db.refresh(submission)
    return submission


@router.get("/submissions", response_model=list[KycSubmissionResponse])
def list_my_submissions(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    submissions = (
        db.query(KycSubmission)
        .options(selectinload(KycSubmission.documents))
        .filter(KycSubmission.user_id == current_user.id)
        .order_by(KycSubmission.created_at.desc())
        .all()
    )
    return submissions


@router.get("/submissions/{submission_id}", response_model=KycSubmissionResponse)
def get_submission(
    submission_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    return _get_submission_or_404(submission_id, current_user, db)


@router.post(
    "/submissions/{submission_id}/documents",
    response_model=KycDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_document(
    submission_id: uuid.UUID,
    doc_type: DocumentType = Form(...),
    file: UploadFile = File(...),
    append_sequence: bool = Form(False),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    submission = _get_submission_or_404(submission_id, current_user, db)

    if submission.status != KycStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Impossible d'ajouter un document lorsque le statut est '{submission.status.value}'.",
        )

    storage_key, mime_type, sha256_hash, is_encrypted = await storage_service.save_kyc_document(
        user_id=current_user.id,
        submission_id=submission.id,
        doc_type=doc_type,
        upload=file,
    )

    # Remplacer les anciens documents de même type uniquement si on n'ajoute pas à une séquence
    if not append_sequence:
        existing_docs = (
            db.query(KycDocument)
            .filter(
                KycDocument.submission_id == submission.id,
                KycDocument.doc_type == doc_type,
            )
            .all()
        )
        for existing_doc in existing_docs:
            old_file = (storage_service.base_path / Path(existing_doc.storage_key)).resolve()
            if storage_service.base_path in old_file.parents and old_file.exists():
                old_file.unlink(missing_ok=True)
            db.delete(existing_doc)
        if existing_docs:
            db.flush()

    doc = KycDocument(
        submission_id=submission.id,
        doc_type=doc_type,
        storage_key=storage_key,
        mime_type=mime_type,
        sha256_hash=sha256_hash,
        is_encrypted=is_encrypted,
    )
    db.add(doc)
    db.commit()
    db.refresh(doc)
    return doc


@router.post("/submissions/{submission_id}/submit", response_model=KycSubmissionResponse)
def submit_for_processing(
    submission_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    submission = _get_submission_or_404(submission_id, current_user, db)

    if submission.status != KycStatus.PENDING:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"La soumission est déjà à l'état '{submission.status.value}'.",
        )

    present_types = {doc.doc_type for doc in submission.documents}
    required_types = {DocumentType.ID_FRONT, DocumentType.SELFIE}
    missing = required_types - present_types
    if missing:
        missing_names = ", ".join(sorted(d.value for d in missing))
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Documents obligatoires manquants avant soumission : {missing_names}.",
        )

    submission.status = KycStatus.PROCESSING
    db.commit()

    process_kyc_submission_task.delay(str(submission.id))

    return _get_submission_or_404(submission.id, current_user, db)


@router.patch("/submissions/{submission_id}/status", response_model=KycSubmissionResponse)
def update_submission_status(
    submission_id: uuid.UUID,
    payload: KycStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    submission = _get_submission_or_404(submission_id, current_user, db)

    if payload.status == submission.status:
        if payload.review_notes is not None:
            submission.review_notes = payload.review_notes
            db.commit()
        return _get_submission_or_404(submission.id, current_user, db)

    allowed = ALLOWED_STATUS_TRANSITIONS.get(submission.status, set())
    if payload.status not in allowed:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Transition interdite de '{submission.status.value}' vers '{payload.status.value}'.",
        )

    submission.status = payload.status
    if payload.review_notes is not None:
        submission.review_notes = payload.review_notes
    db.commit()
    return _get_submission_or_404(submission.id, current_user, db)
