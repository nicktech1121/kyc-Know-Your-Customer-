import hashlib
import uuid
from pathlib import Path

from cryptography.fernet import Fernet
from fastapi import HTTPException, UploadFile, status

from app.core.config import settings
from app.models.kyc import DocumentType

ALLOWED_MIME_TYPES: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
}

MAX_FILE_SIZE_BYTES = 10 * 1024 * 1024  # 10 Mo


class LocalStorageService:
    def __init__(self, base_path: str = settings.LOCAL_STORAGE_PATH) -> None:
        self.base_path = Path(base_path).resolve()
        self.base_path.mkdir(parents=True, exist_ok=True)
        self._fernet = (
            Fernet(settings.DOCUMENT_ENCRYPTION_KEY.encode("utf-8"))
            if settings.DOCUMENT_ENCRYPTION_KEY
            else None
        )

    def resolve_safe_path(self, storage_key: str) -> Path:
        target_path = (self.base_path / Path(storage_key)).resolve()
        if self.base_path not in target_path.parents:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Chemin de stockage invalide.",
            )
        return target_path

    async def save_kyc_document(
        self,
        user_id: uuid.UUID,
        submission_id: uuid.UUID,
        doc_type: DocumentType,
        upload: UploadFile,
    ) -> tuple[str, str, str, bool]:
        mime_type = (upload.content_type or "").lower()
        if mime_type not in ALLOWED_MIME_TYPES:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Type de fichier non autorisé ({mime_type}). Formats acceptés : JPEG, PNG, WEBP.",
            )

        raw_content = await upload.read()
        if not raw_content:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Le fichier envoyé est vide.",
            )

        if len(raw_content) > MAX_FILE_SIZE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Fichier trop volumineux (maximum 10 Mo).",
            )

        sha256_hash = hashlib.sha256(raw_content).hexdigest()
        extension = ALLOWED_MIME_TYPES[mime_type]

        relative_key = Path(str(user_id)) / str(submission_id) / f"{doc_type.value}_{uuid.uuid4().hex}{extension}"
        target_path = self.resolve_safe_path(relative_key.as_posix())
        target_path.parent.mkdir(parents=True, exist_ok=True)

        if self._fernet:
            stored_bytes = self._fernet.encrypt(raw_content)
            is_encrypted = True
        else:
            stored_bytes = raw_content
            is_encrypted = False

        target_path.write_bytes(stored_bytes)
        return relative_key.as_posix(), mime_type, sha256_hash, is_encrypted

    def read_document_bytes(self, storage_key: str, is_encrypted: bool) -> bytes:
        target_path = self.resolve_safe_path(storage_key)
        if not target_path.exists():
            raise FileNotFoundError(f"Document introuvable : {storage_key}")
        data = target_path.read_bytes()
        if is_encrypted:
            if not self._fernet:
                raise RuntimeError("DOCUMENT_ENCRYPTION_KEY manquante pour déchiffrer le document.")
            return self._fernet.decrypt(data)
        return data

    def delete_document(self, storage_key: str) -> None:
        target_path = self.resolve_safe_path(storage_key)
        if target_path.exists():
            target_path.unlink(missing_ok=True)


storage_service = LocalStorageService()
