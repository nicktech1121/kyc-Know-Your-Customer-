import json
import tempfile
import uuid
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path
from typing import Iterator

from sqlalchemy.orm import Session, selectinload

from app.celery_app import celery_app
from app.core.database import SessionLocal
from app.models.kyc import DocumentType, KycDocument, KycStatus, KycSubmission
from app.services.document_parser import document_parser
from app.services.face_service import face_service
from app.services.image_preprocessor import image_preprocessor
from app.services.liveness_service import liveness_service
from app.services.ocr_service import ocr_service
from app.services.storage import storage_service

AUTO_APPROVE_MIN_SCORE = 0.72
MIN_STATIC_DELTA_YAW = 3.5


# >>> AJOUT EXPIRATION : fonctions d'analyse et de rejet automatique si le document est périmétre
# >>> AJOUT VALIDATION EXPIRATION : contrôle renforcé de validité avant rejet automatique
def _parse_expiration_date(raw_value: object) -> date | None:
    """Convertit une date d'expiration valide (MRZ YYMMDD, ISO, FR ou date/datetime) en date."""
    if raw_value is None or isinstance(raw_value, bool):
        return None
    if isinstance(raw_value, datetime):
        parsed = raw_value.date()
    elif isinstance(raw_value, date):
        parsed = raw_value
    else:
        text = str(raw_value).strip()
        if not text:
            return None

        parsed = None

        # Format MRZ à 6 chiffres YYMMDD (ex. "240815" -> 2024-08-15 ; <= 50 => années 2000)
        if len(text) == 6 and text.isdigit():
            yy = int(text[:2])
            mm = int(text[2:4])
            dd = int(text[4:6])
            year = 2000 + yy if yy <= 50 else 1900 + yy
            try:
                parsed = date(year, mm, dd)
            except ValueError:
                parsed = None
        else:
            for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%Y/%m/%d", "%d.%m.%Y"):
                try:
                    parsed = datetime.strptime(text, fmt).date()
                    break
                except ValueError:
                    continue

    if parsed is None:
        return None

    # Garde-fou de plage calendaire : rejette toute année aberrante (ex. erreur OCR)
    if not (1990 <= parsed.year <= 2100):
        return None

    return parsed


def _check_expired_document(extracted_data: dict) -> tuple[bool, date | None, str | None]:
    """
    Vérifie si extracted_data contient une date d'expiration valide et dépassée.
    Retourne (is_expired, expiry_dt, reason).
    """
    if not isinstance(extracted_data, dict):
        return False, None, None

    raw_expiry = (
        extracted_data.get("expiry_date")
        or extracted_data.get("expiration_date")
        or extracted_data.get("date_of_expiry")
        or extracted_data.get("valid_until")
    )
    expiry_dt = _parse_expiration_date(raw_expiry)

    # Sans date d'expiration valide et exploitable, pas de rejet automatique par péremption
    if expiry_dt is None:
        return False, None, None

    source = extracted_data.get("source")

    # Si la lecture vient d'une MRZ avec checksum invalide, ne pas rejeter automatiquement
    if source in {"MRZ_TD1", "MRZ_TD3"} and extracted_data.get("mrz_checksum_valid") is False:
        return False, expiry_dt, None

    # Si la lecture vient du fallback OCR_REGEX, exiger qu'il y ait au moins 2 dates
    # (pour éviter de confondre une date unique avec l'expiration)
    if source == "OCR_REGEX":
        dates_count = extracted_data.get("dates_found_count")
        if dates_count is not None and int(dates_count) < 2:
            return False, expiry_dt, None

    if expiry_dt < date.today():
        reason = (
            f"Rejet automatique : document d'identité expiré depuis le "
            f"{expiry_dt.strftime('%d/%m/%Y')}."
        )
        return True, expiry_dt, reason

    return False, expiry_dt, None
# <<< FIN VALIDATION EXPIRATION
# <<< FIN AJOUT EXPIRATION


@contextmanager
def _decrypted_temp_file(doc: KycDocument) -> Iterator[Path]:
    """Déchiffre un document dans un fichier temporaire et le supprime dans finally."""
    raw_bytes = storage_service.read_document_bytes(doc.storage_key, doc.is_encrypted)
    suffix = Path(doc.storage_key).suffix or ".jpg"
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
    tmp_path = Path(tmp.name)
    try:
        tmp.write(raw_bytes)
        tmp.flush()
        tmp.close()
        yield tmp_path
    finally:
        if not tmp.closed:
            tmp.close()
        tmp_path.unlink(missing_ok=True)


@contextmanager
def _decrypted_temp_files(docs: list[KycDocument]) -> Iterator[list[Path]]:
    """Déchiffre plusieurs documents dans des fichiers temporaires et les supprime dans finally."""
    paths: list[Path] = []
    try:
        for doc in docs:
            raw_bytes = storage_service.read_document_bytes(doc.storage_key, doc.is_encrypted)
            suffix = Path(doc.storage_key).suffix or ".jpg"
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=suffix)
            tmp_path = Path(tmp.name)
            tmp.write(raw_bytes)
            tmp.flush()
            tmp.close()
            paths.append(tmp_path)
        yield paths
    finally:
        for p in paths:
            p.unlink(missing_ok=True)


def _compute_confidence_score(
    ocr_lines: list[dict],
    extracted_data: dict,
    liveness_result: dict,
    active_liveness_result: dict,
    face_result: dict,
) -> float:
    # 1. Score OCR + validité MRZ (sur 0.30)
    if ocr_lines:
        avg_ocr_conf = sum(line.get("confidence", 0.0) for line in ocr_lines) / len(ocr_lines)
        text_coverage = min(len(ocr_lines) / 6.0, 1.0)
        mrz_bonus = 1.15 if extracted_data.get("mrz_checksum_valid") is True else 1.0
        ocr_score = min(0.30, 0.30 * avg_ocr_conf * (0.5 + 0.5 * text_coverage) * mrz_bonus)
    else:
        ocr_score = 0.0

    # 2. Score de vivacité passive + active (sur 0.20)
    passive_val = float(liveness_result.get("liveness_score", 0.0))
    if active_liveness_result.get("active_checked"):
        active_val = float(active_liveness_result.get("score", 0.0))
        combined_liveness = 0.65 * passive_val + 0.35 * active_val
    else:
        combined_liveness = passive_val
    liveness_component = 0.20 * min(1.0, max(0.0, combined_liveness))

    # 3. Score biométrique facial (sur 0.50)
    similarity = float(face_result.get("similarity", 0.0))
    if face_result.get("error"):
        face_score = 0.0
    else:
        normalized_sim = max(0.0, min(1.0, (similarity - 0.2) / 0.6))
        face_score = 0.50 * normalized_sim

    return round(max(0.0, min(1.0, ocr_score + liveness_component + face_score)), 4)


def _decide_status(
    score: float,
    liveness_result: dict,
    active_liveness_result: dict,
    face_result: dict,
    # >>> AJOUT EXPIRATION : paramètre optionnel indiquant si le document est expiré
    doc_expired: bool = False,
    expiration_reason: str | None = None,
    # <<< FIN AJOUT EXPIRATION
) -> tuple[KycStatus, str]:
    # >>> AJOUT EXPIRATION : rejet immédiat prioritaire avant même le matching facial ou l'approbation
    if doc_expired:
        detail = expiration_reason or "Rejet automatique : document d'identité expiré."
        return (
            KycStatus.REJECTED,
            f"{detail} (score={score}).",
        )
    # <<< FIN AJOUT EXPIRATION
    # 1. Erreur technique de détection (ex: aucun visage trouvé sur la CNI ou le selfie) -> Revue manuelle
    if face_result.get("error"):
        return (
            KycStatus.UNDER_REVIEW,
            f"Revue manuelle requise : {face_result.get('error')} (score={score}).",
        )

    # 2. Visages détectés mais personnes différentes -> Rejet automatique immédiat
    if not face_result.get("matched"):
        return (
            KycStatus.REJECTED,
            f"Rejet automatique : le visage du selfie ne correspond pas à la pièce d'identité (similarité={face_result.get('similarity')}, score={score}).",
        )

    # 3. Visage correspondant, mais suspicion de fraude à la vivacité passive -> Revue manuelle
    if not liveness_result.get("is_live"):
        reasons = ", ".join(liveness_result.get("reasons", [])) or "score insuffisant"
        return (
            KycStatus.UNDER_REVIEW,
            f"Alerte vivacité selfie ({reasons}) — revue manuelle requise (score={score}).",
        )

    # 4. Vérification active : ne force la revue manuelle que si le mouvement est quasi nul (< 3.5°)
    yaws = active_liveness_result.get("yaws") or []
    delta_yaw = (max(yaws) - min(yaws)) if len(yaws) >= 2 else None
    active_failed = bool(
        active_liveness_result.get("active_checked")
        and not active_liveness_result.get("passed")
    )
    if active_failed and delta_yaw is not None and delta_yaw < MIN_STATIC_DELTA_YAW:
        reason = active_liveness_result.get("reason") or "mouvement quasi nul"
        return (
            KycStatus.UNDER_REVIEW,
            f"Alerte vivacité active ({reason}) — revue manuelle requise (score={score}).",
        )

    # 5. Visage validé + vivacité passive validée + score suffisant -> Approbation automatique
    if score >= AUTO_APPROVE_MIN_SCORE:
        suffix = (
            f" [Note vivacité active : {active_liveness_result.get('reason')}]"
            if active_failed
            else ""
        )
        return (
            KycStatus.APPROVED,
            f"Validation automatique approuvée (score={score}, similarité={face_result.get('similarity')}, vivacité={liveness_result.get('liveness_score')}){suffix}.",
        )

    # 6. Cas limite (score global < AUTO_APPROVE_MIN_SCORE) -> Revue manuelle
    return (
        KycStatus.UNDER_REVIEW,
        f"Envoyé en revue manuelle pour vérification complémentaire (score={score}, similarité={face_result.get('similarity')}).",
    )


def process_submission_sync(submission_id: uuid.UUID, db: Session) -> KycSubmission:
    submission = (
        db.query(KycSubmission)
        .options(selectinload(KycSubmission.documents))
        .filter(KycSubmission.id == submission_id)
        .first()
    )
    if not submission:
        raise ValueError(f"Soumission {submission_id} introuvable")

    submission.status = KycStatus.PROCESSING
    db.commit()

    docs_by_type: dict[DocumentType, KycDocument] = {}
    selfie_docs: list[KycDocument] = []
    for doc in submission.documents:
        if doc.doc_type == DocumentType.SELFIE:
            selfie_docs.append(doc)
        else:
            docs_by_type[doc.doc_type] = doc

    # Trier chronologiquement si plusieurs selfies sont enregistrés pour la séquence
    selfie_docs.sort(key=lambda d: getattr(d, "created_at", None) or d.id)

    front_doc = docs_by_type.get(DocumentType.ID_FRONT)
    back_doc = docs_by_type.get(DocumentType.ID_BACK)
    selfie_doc = selfie_docs[-1] if selfie_docs else None

    ocr_lines: list[dict] = []
    ocr_texts: list[str] = []

    if front_doc:
        with _decrypted_temp_file(front_doc) as front_tmp:
            preprocessed_front, front_quality = image_preprocessor.prepare_for_ocr(front_tmp)
            try:
                front_ocr = ocr_service.extract_text(preprocessed_front)
            finally:
                preprocessed_front.unlink(missing_ok=True)

            ocr_lines.extend(front_ocr.get("lines", []))
            if front_quality.get("is_blurry"):
                ocr_texts.append(
                    f"[ALERTE QUALITÉ RECTO] Image potentiellement floue (netteté={front_quality.get('blur_score')})."
                )
            if front_ocr.get("raw_text"):
                ocr_texts.append(
                    f"[RECTO - netteté={front_quality.get('blur_score')}]\n{front_ocr['raw_text']}"
                )

    if back_doc:
        with _decrypted_temp_file(back_doc) as back_tmp:
            preprocessed_back, back_quality = image_preprocessor.prepare_for_ocr(back_tmp)
            try:
                back_ocr = ocr_service.extract_text(preprocessed_back)
            finally:
                preprocessed_back.unlink(missing_ok=True)

            ocr_lines.extend(back_ocr.get("lines", []))
            if back_quality.get("is_blurry"):
                ocr_texts.append(
                    f"[ALERTE QUALITÉ VERSO] Image potentiellement floue (netteté={back_quality.get('blur_score')})."
                )
            if back_ocr.get("raw_text"):
                ocr_texts.append(
                    f"[VERSO - netteté={back_quality.get('blur_score')}]\n{back_ocr['raw_text']}"
                )

    # Extraction structurée MRZ / CNI
    extracted_data = document_parser.extract_structured_data(ocr_lines)
 
    # >>> AJOUT EXPIRATION : détection de péremption juste après extraction des données structurées
    doc_expired, expiry_dt, expiration_reason = _check_expired_document(extracted_data)
    if expiry_dt is not None and isinstance(extracted_data, dict):
        extracted_data["parsed_expiration_date"] = expiry_dt.isoformat()
        extracted_data["is_expired"] = doc_expired
    # <<< FIN AJOUT EXPIRATION
    # Vivacité passive + vivacité active + comparaison biométrique sur images brutes
    active_liveness_result: dict = {
        "active_checked": False,
        "passed": True,
        "score": 1.0,
        "yaws": [],
        "reason": "",
    }

    if selfie_doc:
        with _decrypted_temp_file(selfie_doc) as selfie_tmp:
            liveness_result = liveness_service.check_selfie_liveness(selfie_tmp)
            if front_doc:
                with _decrypted_temp_file(front_doc) as front_tmp:
                    face_result = face_service.compare_faces(front_tmp, selfie_tmp)
            else:
                face_result = {
                    "matched": False,
                    "similarity": 0.0,
                    "error": "Document recto manquant",
                }

        # Si plusieurs images de selfie sont présentes (ex. séquence 3 frames), vérifier la pose 3D
        if len(selfie_docs) >= 2:
            with _decrypted_temp_files(selfie_docs[-3:]) as frame_tmps:
                active_liveness_result = liveness_service.check_active_liveness_frames(frame_tmps)
    else:
        liveness_result = {
            "is_live": False,
            "liveness_score": 0.0,
            "fas_real_score": None,
            "moire_ratio": None,
            "reasons": ["Selfie manquant"],
        }
        face_result = {
            "matched": False,
            "similarity": 0.0,
            "error": "Selfie manquant",
        }

    score = _compute_confidence_score(
        ocr_lines, extracted_data, liveness_result, active_liveness_result, face_result
    )
    # >>> AJOUT EXPIRATION : passage de doc_expired et expiration_reason à _decide_status
    next_status, note = _decide_status(
        score,
        liveness_result,
        active_liveness_result,
        face_result,
        doc_expired=doc_expired,
        expiration_reason=expiration_reason,
    )
    # <<< FIN AJOUT EXPIRATION

    fas_val = liveness_result.get("fas_real_score")
    moire_val = liveness_result.get("moire_ratio")
    yaws_list = active_liveness_result.get("yaws") or []
    yaw_span_val = (max(yaws_list) - min(yaws_list)) if len(yaws_list) >= 2 else 0.0

    diagnostic_block = "\n".join([
        "--- DIAGNOSTIC VIVACITÉ & ANTI-SPOOFING ---",
        f"fas_real_score : {f'{fas_val:.4f}' if fas_val is not None else 'N/A'}",
        f"liveness_score : {float(liveness_result.get('liveness_score', 0.0)):.4f}",
        f"moire_ratio    : {f'{float(moire_val):.2f}' if moire_val is not None else 'N/A'}",
        f"yaw_span_deg   : {yaw_span_val:.1f}",
        f"yaws_list      : {yaws_list}",
    ])

    structured_block = f"Champs extraits :\n{json.dumps(extracted_data, ensure_ascii=False, indent=2)}"
    extracted_summary = "\n\n".join(ocr_texts)[:800]

    parts = [note, diagnostic_block, structured_block]
    if active_liveness_result.get("active_checked"):
        parts.append(f"Vivacité active : {active_liveness_result.get('reason')}")
    if extracted_summary:
        parts.append(f"OCR brut :\n{extracted_summary}")

    full_note = "\n\n".join(parts)

    submission.confidence_score = score
    submission.liveness_score = liveness_result.get("liveness_score")
    submission.extracted_data = extracted_data
    submission.status = next_status
    submission.review_notes = full_note[:2000]
    db.commit()
    db.refresh(submission)
    return submission


@celery_app.task(name="kyc.process_submission")
def process_kyc_submission_task(submission_id_str: str) -> dict:
    db = SessionLocal()
    try:
        sub = process_submission_sync(uuid.UUID(submission_id_str), db)
        return {
            "submission_id": str(sub.id),
            "status": sub.status.value,
            "confidence_score": sub.confidence_score,
            "liveness_score": sub.liveness_score,
            "extracted_data": sub.extracted_data,
        }
    finally:
        db.close()
