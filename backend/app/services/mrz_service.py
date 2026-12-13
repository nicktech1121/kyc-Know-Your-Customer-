from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

MRZ_WEIGHTS = (7, 3, 1)
CHAR_VALUES = {str(i): i for i in range(10)}
for idx, ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    CHAR_VALUES[ch] = idx + 10
CHAR_VALUES["<"] = 0

NUMERIC_FIXES = {
    "O": "0",
    "Q": "0",
    "D": "0",
    "I": "1",
    "L": "1",
    "Z": "2",
    "S": "5",
    "B": "8",
}


@dataclass
class MrzCheckResult:
    enabled: bool
    detected: bool
    valid: bool
    reason: str
    parsed: dict[str, str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "detected": self.detected,
            "valid": self.valid,
            "reason": self.reason,
            "parsed": self.parsed,
        }


def _check_digit(value: str) -> str:
    total = sum(CHAR_VALUES.get(ch.upper(), 0) * MRZ_WEIGHTS[i % 3] for i, ch in enumerate(value))
    return str(total % 10)


def _to_digits(field: str) -> str:
    return "".join(NUMERIC_FIXES.get(ch.upper(), ch.upper()) for ch in field)


def _normalize_line(raw: str) -> str:
    cleaned = re.sub(r"[«»‹›—–−]", "<", raw.upper())
    cleaned = re.sub(r"[^A-Z0-9<]", "", cleaned)
    if len(cleaned) > 44:
        cleaned = cleaned[-44:]
    return cleaned.ljust(44, "<")


def extract_td3_from_ocr_text(ocr_text: str | None) -> tuple[str, str] | None:
    if not ocr_text:
        return None
    candidates: list[str] = []
    for raw_line in ocr_text.splitlines():
        compact = re.sub(r"\s+", "", raw_line.upper())
        alnum_or_chev = re.sub(r"[^A-Z0-9<]", "", compact)
        if "<" in alnum_or_chev and len(alnum_or_chev) >= 32:
            candidates.append(_normalize_line(alnum_or_chev))
    if len(candidates) >= 2:
        return candidates[-2], candidates[-1]
    return None


def verify_passport_mrz(
    ocr_text: str | None = None,
    image_bytes: bytes | None = None,
    ocr_reader_fn: Any = None,
) -> MrzCheckResult:
    enabled = os.getenv("ENABLE_MRZ_CHECK", "true").lower() in ("1", "true", "yes")
    if not enabled:
        return MrzCheckResult(False, False, True, "mrz_disabled", {})

    text = (ocr_text or "").strip()

    # Si l'OCR n'a pas encore été exécuté sur l'image mais qu'une fonction OCR est fournie
    if not text and image_bytes and callable(ocr_reader_fn):
        try:
            text = str(ocr_reader_fn(image_bytes) or "")
        except Exception:
            return MrzCheckResult(True, False, True, "ocr_call_failed_fallback", {})

    lines = extract_td3_from_ocr_text(text)
    if not lines:
        return MrzCheckResult(True, False, True, "mrz_not_found_fallback", {})

    line1, line2 = lines
    doc_type = line1[0]
    issuing_state = line1[2:5].replace("<", "")
    names_raw = line1[5:44]
    name_parts = names_raw.split("<<", 1)
    surname = name_parts[0].replace("<", " ").strip()
    given_names = (name_parts[1] if len(name_parts) > 1 else "").replace("<", " ").strip()

    doc_number = line2[0:9].replace("<", "")
    doc_cd = _to_digits(line2[9:10])
    nationality = line2[10:13].replace("<", "")
    birth_date = _to_digits(line2[13:19])
    birth_cd = _to_digits(line2[19:20])
    sex = line2[20:21]
    expiry_date = _to_digits(line2[21:27])
    expiry_cd = _to_digits(line2[27:28])
    personal_num = line2[28:42]
    personal_cd = _to_digits(line2[42:43])
    final_cd = _to_digits(line2[43:44])

    ok_doc = doc_cd == _check_digit(line2[0:9])
    ok_birth = birth_cd == _check_digit(birth_date)
    ok_expiry = expiry_cd == _check_digit(expiry_date)
    ok_personal = personal_cd == _check_digit(personal_num)
    composite = (
        f"{line2[0:10]}{birth_date}{birth_cd}"
        f"{expiry_date}{expiry_cd}{personal_num}{personal_cd}"
    )
    ok_final = final_cd == _check_digit(composite)

    # Validation principale : type passeport + clés critiques (numéro, naissance, expiration)
    is_valid = (doc_type == "P") and ok_doc and ok_birth and ok_expiry
    reason = (
        "mrz_valid"
        if is_valid
        else f"mrz_check_failed(type={doc_type},doc={ok_doc},birth={ok_birth},exp={ok_expiry},final={ok_final})"
    )

    return MrzCheckResult(
        enabled=True,
        detected=True,
        valid=is_valid,
        reason=reason,
        parsed={
            "doc_type": doc_type,
            "issuing_state": issuing_state,
            "surname": surname,
            "given_names": given_names,
            "document_number": doc_number,
            "nationality": nationality,
            "birth_date": birth_date,
            "sex": sex,
            "expiry_date": expiry_date,
        },
    )
