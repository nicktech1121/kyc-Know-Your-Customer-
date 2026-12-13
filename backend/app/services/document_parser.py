#import re
#from difflib import SequenceMatcher
#from typing import Any
#
#MRZ_WEIGHTS = (7, 3, 1)
#
#STOP_WORDS = {
#    "REPUBLIQUE",
#    "REPUBLIC",
#    "REPUBLIQUEDUCAMEROUN",
#    "REPUBLICOFCAMEROON",
#    "CAMEROUN",
#    "CAMEROON",
#    "NATIONALE",
#    "NATIONAL",
#    "ATIONALE",
#    "IDENTITE",
#    "IDENTITY",
#    "CARTE",
#    "CARD",
#    "AUTORITE",
#    "SIGNATURE",
#    "TITULAIRE",
#    "HOLDER",
#    "MINISTERE",
#    "DELEGATION",
#    "SURETE",
#    "PAIX",
#    "TRAVAIL",
#    "PATRIE",
#    "PEACE",
#    "WORK",
#    "FATHERLAND",
#    "POSTULANT",
#    "SANTCHOU",
#}
#
#
#def _mrz_char_value(ch: str) -> int:
#    if ch == "<":
#        return 0
#    if "0" <= ch <= "9":
#        return ord(ch) - ord("0")
#    if "A" <= ch <= "Z":
#        return ord(ch) - ord("A") + 10
#    return 0
#
#
#def _compute_mrz_check_digit(data: str) -> str:
#    total = sum(
#        _mrz_char_value(ch) * MRZ_WEIGHTS[idx % 3]
#        for idx, ch in enumerate(data)
#    )
#    return str(total % 10)
#
#
#def _format_mrz_date(yymmdd: str, is_expiry: bool = False) -> str | None:
#    if len(yymmdd) != 6 or not yymmdd.isdigit():
#        return None
#    yy = int(yymmdd[:2])
#    mm = yymmdd[2:4]
#    dd = yymmdd[4:6]
#    if not (1 <= int(mm) <= 12 and 1 <= int(dd) <= 31):
#        return None
#    century = "20" if (is_expiry or yy <= 35) else "19"
#    return f"{century}{yy:02d}-{mm}-{dd}"
#
#
#def _clean_mrz_line(raw: str) -> str:
#    cleaned = (
#        raw.upper()
#        .replace(" ", "")
#        .replace("«", "<")
#        .replace("‹", "<")
#        .replace("(", "<")
#        .replace("{", "<")
#    )
#    return re.sub(r"[^A-Z0-9<]", "<", cleaned)
#
#
#def _parse_names(raw_names: str) -> tuple[str | None, str | None]:
#    stripped = raw_names.rstrip("<")
#    if "<<" in stripped:
#        parts = stripped.split("<<", 1)
#    else:
#        parts = stripped.split("<", 1)
#    surname = parts[0].replace("<", " ").strip() or None
#    given_names = parts[1].replace("<", " ").strip() if len(parts) > 1 else None
#    return surname, given_names
#
#
#def _extract_after_label(lines: list[str], label_patterns: list[str]) -> str | None:
#    for idx, line in enumerate(lines):
#        upper_line = line.upper().strip()
#        for pat in label_patterns:
#            m = re.search(rf"{pat}\s*[:./-]?\s*([A-ZÀ-ÿ' -]{{2,}})$", upper_line)
#            if m:
#                val = m.group(1).strip(" :.-")
#                if val and val not in STOP_WORDS and not any(sw in val for sw in ("PRENOM", "SURNAME", "GIVEN")):
#                    return val
#
#            if re.search(rf"^{pat}$", upper_line):
#                for offset in (1, 2):
#                    if idx + offset < len(lines):
#                        candidate = lines[idx + offset].strip(" :.-").upper()
#                        if (
#                            len(candidate) >= 2
#                            and candidate not in STOP_WORDS
#                            and not any(c.isdigit() for c in candidate)
#                            and not any(kw in candidate for kw in ("NOM", "PRENOM", "SURNAME", "GIVEN", "DATE", "SEXE"))
#                        ):
#                            return candidate
#    return None
#
#
#def _reconcile_name(mrz_val: str | None, recto_val: str | None) -> str | None:
#    """Privilégie l'orthographe du recto (ex: SOH-TCHOUDA) si elle correspond à la MRZ (SOHKTCHOUDA)."""
#    if not mrz_val:
#        return recto_val
#    if not recto_val:
#        return mrz_val
#    ratio = SequenceMatcher(None, mrz_val.replace(" ", ""), recto_val.replace("-", "").replace(" ", "")).ratio()
#    return recto_val if ratio >= 0.80 else mrz_val
#
#
#class DocumentParser:
#    def extract_structured_data(self, ocr_lines: list[dict[str, Any]]) -> dict[str, Any]:
#        raw_texts = [str(item.get("text", "")).strip() for item in ocr_lines if item.get("text")]
#
#        recto_last_name = _extract_after_label(raw_texts, [r"NOM\s*[/I]?\s*SURNAME", r"NOM", r"SURNAME"])
#        recto_first_name = _extract_after_label(
#            raw_texts,
#            [r"PR[EÉ]NOMS?\s*[/I]?\s*GIVEN\s*NAMES?", r"PR[EÉ]NOMS?", r"GIVEN\s*NAMES?"],
#        )
#
#        # 1. Recherche des lignes MRZ TD1
#        td1_parsed = self._find_and_parse_td1(raw_texts)
#        if td1_parsed:
#            td1_parsed["last_name"] = _reconcile_name(td1_parsed.get("last_name"), recto_last_name)
#            td1_parsed["first_name"] = _reconcile_name(td1_parsed.get("first_name"), recto_first_name)
#            return td1_parsed
#
#        # 2. Recherche des lignes MRZ TD3 (Passeports)
#        mrz_candidates = [
#            _clean_mrz_line(t)[:44].ljust(44, "<")
#            for t in raw_texts
#            if "/" not in t and len(_clean_mrz_line(t)) >= 40 and "<" in _clean_mrz_line(t)
#        ]
#        if len(mrz_candidates) >= 2:
#            td3_parsed = self._parse_td3(mrz_candidates[-2:])
#            td3_parsed["last_name"] = _reconcile_name(td3_parsed.get("last_name"), recto_last_name)
#            td3_parsed["first_name"] = _reconcile_name(td3_parsed.get("first_name"), recto_first_name)
#            return td3_parsed
#
#        # 3. Fallback contextuel (recto/verso)
#        return self._parse_fallback_text(raw_texts, recto_last_name, recto_first_name)
#
#    def _find_and_parse_td1(self, raw_texts: list[str]) -> dict[str, Any] | None:
#        l1_match: str | None = None
#        l2_match: str | None = None
#        l3_match: str | None = None
#
#        for raw in raw_texts:
#            # Une vraie ligne MRZ ne contient jamais d'espaces ni de slash '/'
#            if "/" in raw or " " in raw:
#                continue
#
#            c = _clean_mrz_line(raw)
#            if len(c) < 18:
#                continue
#
#            if not l1_match and re.match(r"^(?:I<|ID|IP|AC)[A-Z]{3}[A-Z0-9<]{9,}", c):
#                l1_match = c[:30].ljust(30, "<")
#            elif not l2_match and re.match(r"^\d{6}[0-9<][MF<]\d{6}[0-9<][A-Z]{3}", c):
#                l2_match = c[:30].ljust(30, "<")
#            elif (
#                not l3_match
#                and "<" in c
#                and re.match(r"^[A-Z]+<[A-Z<]+$", c)
#                and not c.startswith(("I<", "ID", "P<"))
#            ):
#                l3_match = c[:30].ljust(30, "<")
#
#        if l1_match and l2_match and l3_match:
#            return self._parse_td1([l1_match, l2_match, l3_match])
#        return None
#
#    def _parse_td1(self, lines: list[str]) -> dict[str, Any]:
#        l1, l2, l3 = lines[0], lines[1], lines[2]
#        doc_type = l1[0:2].replace("<", "")
#        issuing_country = l1[2:5].replace("<", "")
#        doc_number = l1[5:14].replace("<", "")
#        doc_check = l1[14]
#        optional_data = l1[15:30].replace("<", "")
#
#        birth_raw = l2[0:6]
#        birth_check = l2[6]
#        sex = l2[7] if l2[7] in {"M", "F"} else None
#        expiry_raw = l2[8:14]
#        expiry_check = l2[14]
#        nationality = l2[15:18].replace("<", "")
#
#        surname, given_names = _parse_names(l3)
#
#        valid_checks = (
#            _compute_mrz_check_digit(l1[5:14]) == doc_check,
#            _compute_mrz_check_digit(birth_raw) == birth_check,
#            _compute_mrz_check_digit(expiry_raw) == expiry_check,
#        )
#
#        primary_doc_number = optional_data if len(optional_data) >= 8 else doc_number
#
#        return {
#            "source": "MRZ_TD1",
#            "mrz_checksum_valid": all(valid_checks),
#            "document_type": doc_type or "ID",
#            "issuing_country": issuing_country or None,
#            "document_number": primary_doc_number or None,
#            "last_name": surname,
#            "first_name": given_names,
#            "birth_date": _format_mrz_date(birth_raw, is_expiry=False),
#            "expiry_date": _format_mrz_date(expiry_raw, is_expiry=True),
#            "sex": sex,
#            "nationality": nationality or None,
#        }
#
#    def _parse_td3(self, lines: list[str]) -> dict[str, Any]:
#        l1, l2 = lines[0], lines[1]
#        doc_type = l1[0:2].replace("<", "")
#        issuing_country = l1[2:5].replace("<", "")
#        surname, given_names = _parse_names(l1[5:44])
#
#        doc_number = l2[0:9].replace("<", "")
#        doc_check = l2[9]
#        nationality = l2[10:13].replace("<", "")
#        birth_raw = l2[13:19]
#        birth_check = l2[19]
#        sex = l2[20] if l2[20] in {"M", "F"} else None
#        expiry_raw = l2[21:27]
#        expiry_check = l2[27]
#
#        valid_checks = (
#            _compute_mrz_check_digit(l2[0:9]) == doc_check,
#            _compute_mrz_check_digit(birth_raw) == birth_check,
#            _compute_mrz_check_digit(expiry_raw) == expiry_check,
#        )
#
#        return {
#            "source": "MRZ_TD3",
#            "mrz_checksum_valid": all(valid_checks),
#            "document_type": doc_type or "P",
#            "issuing_country": issuing_country or None,
#            "document_number": doc_number or None,
#            "last_name": surname,
#            "first_name": given_names,
#            "birth_date": _format_mrz_date(birth_raw, is_expiry=False),
#            "expiry_date": _format_mrz_date(expiry_raw, is_expiry=True),
#            "sex": sex,
#            "nationality": nationality or None,
#        }
#
#    def _parse_fallback_text(
#        self,
#        lines: list[str],
#        last_name: str | None,
#        first_name: str | None,
#    ) -> dict[str, Any]:
#        full_text = "\n".join(lines).upper()
#
#        doc_number = None
#        for candidate in re.findall(r"\b([A-Z]{2}\d{8}|\d{9})\b", full_text):
#            if candidate not in STOP_WORDS:
#                doc_number = candidate
#                break
#
#        dates = re.findall(r"\b(\d{2}[./-]\d{2}[./-]\d{4})\b", full_text)
#        sorted_dates = sorted(dates, key=lambda d: int(d[-4:])) if dates else []
#
#        sex_match = re.search(r"(?:SEXE|SEX)\s*[:./-]?\s*\b([MF])\b", full_text)
#        sex = sex_match.group(1) if sex_match else None
#
#        issuing_country = "CMR" if "CAMEROUN" in full_text or "CAMEROON" in full_text else None
#        nationality = "CMR" if "CAMEROUN" in full_text or "CAMEROON" in full_text else None
#
#        return {
#            "source": "OCR_REGEX",
#            "mrz_checksum_valid": None,
#            "document_type": "ID",
#            "issuing_country": issuing_country,
#            "document_number": doc_number,
#            "last_name": last_name,
#            "first_name": first_name,
#            "birth_date": sorted_dates[0] if len(sorted_dates) >= 1 else None,
#            "expiry_date": sorted_dates[-1] if len(sorted_dates) >= 2 else None,
#            "sex": sex,
#            "nationality": nationality,
#        }
#
#
#document_parser = DocumentParser()



import re
from difflib import SequenceMatcher
from typing import Any

MRZ_WEIGHTS = (7, 3, 1)

STOP_WORDS = {
    "REPUBLIQUE",
    "REPUBLIC",
    "REPUBLIQUEDUCAMEROUN",
    "REPUBLICOFCAMEROON",
    "CAMEROUN",
    "CAMEROON",
    "NATIONALE",
    "NATIONAL",
    "ATIONALE",
    "IDENTITE",
    "IDENTITY",
    "CARTE",
    "CARD",
    "AUTORITE",
    "SIGNATURE",
    "TITULAIRE",
    "HOLDER",
    "MINISTERE",
    "DELEGATION",
    "SURETE",
    "PAIX",
    "TRAVAIL",
    "PATRIE",
    "PEACE",
    "WORK",
    "FATHERLAND",
    "POSTULANT",
    "SANTCHOU",
    "SUMAME",
    "SURNAME",
    "GIVEN",
    "GIVENNAMES",
    "PRENOM",
    "PRENOMS",
    "PASSPORT",
    "PASSEPORT",
    "NATIONALITY",
    "NATIONALITE",
}

_LABEL_NOISE_RE = re.compile(
    r"\b(?:NOM|PRENOM|PRENOMS|SURNAME|SUMAME|GIVEN|NAMES?|GIVENNAMES|SEXE?|SEX|DATE|BIRTH|EXPIRY|ISSUE)\b",
    re.IGNORECASE,
)

_OCR_DIGIT_MAP = str.maketrans({
    "O": "0",
    "Q": "0",
    "D": "0",
    "I": "1",
    "L": "1",
    "Z": "2",
    "S": "5",
    "B": "8",
})


def _mrz_char_value(ch: str) -> int:
    if ch == "<":
        return 0
    if "0" <= ch <= "9":
        return ord(ch) - ord("0")
    if "A" <= ch <= "Z":
        return ord(ch) - ord("A") + 10
    return 0


def _compute_mrz_check_digit(data: str) -> str:
    total = sum(
        _mrz_char_value(ch) * MRZ_WEIGHTS[idx % 3]
        for idx, ch in enumerate(data)
    )
    return str(total % 10)


def _to_mrz_digits(value: str) -> str:
    return value.upper().translate(_OCR_DIGIT_MAP)


def _format_mrz_date(yymmdd: str, is_expiry: bool = False) -> str | None:
    digits = _to_mrz_digits(yymmdd)
    if len(digits) != 6 or not digits.isdigit():
        return None
    yy = int(digits[:2])
    mm = digits[2:4]
    dd = digits[4:6]
    if not (1 <= int(mm) <= 12 and 1 <= int(dd) <= 31):
        return None
    century = "20" if (is_expiry or yy <= 35) else "19"
    return f"{century}{yy:02d}-{mm}-{dd}"


def _clean_mrz_line(raw: str) -> str:
    cleaned = (
        raw.upper()
        .replace(" ", "")
        .replace("«", "<")
        .replace("‹", "<")
        .replace("(", "<")
        .replace("{", "<")
    )
    return re.sub(r"[^A-Z0-9<]", "<", cleaned)


def _parse_names(raw_names: str) -> tuple[str | None, str | None]:
    stripped = raw_names.strip("<")
    if "<<" in stripped:
        parts = stripped.split("<<", 1)
    else:
        parts = stripped.split("<", 1)
    surname = parts[0].replace("<", " ").strip() or None
    given_names = parts[1].replace("<", " ").strip() if len(parts) > 1 else None
    return surname or None, given_names or None


#def _extract_after_label(lines: list[str], label_patterns: list[str]) -> str | None:
#    for idx, line in enumerate(lines):
#        upper_line = line.upper().strip()
#        for pat in label_patterns:
#            m = re.search(rf"{pat}\s*[:=]\s*([A-ZÀ-ÿ' -]{{2,}})$", upper_line)
#            if m:
#                val = m.group(1).strip(" :.-")
#                if (
#                    val
#                    and val not in STOP_WORDS
#                    and not _LABEL_NOISE_RE.search(val)
#                ):
#                    return val
#
#            if re.search(rf"(?:^|[/\s]){pat}(?:$|[/\s:])", upper_line):
#                for offset in (1, 2):
#                    if idx + offset < len(lines):
#                        candidate = lines[idx + offset].strip(" :.-").upper()
#                        if (
#                            len(candidate) >= 2
#                            and candidate not in STOP_WORDS
#                            and "<" not in candidate
#                            and not any(c.isdigit() for c in candidate)
#                            and not _LABEL_NOISE_RE.search(candidate)
#                        ):
#                            return candidate
#    return None
def _extract_after_label(lines: list[str], label_patterns: list[str]) -> str | None:
    label_line_re = re.compile(
        r"^(?:NOM|PR[EÉ0]NOMS?|SURNAME|SUMAME|GIVEN\s*NAMES?|GIVENNAMES?|GIVEN|NAMES?|SEXE?|SEX|DATE\s+DE\s+NAISSANCE|DATE\s+OF\s+BIRTH|LIEU\s+DE\s+NAISSANCE|PLACE\s+OF\s+BIRTH|NATIONALIT[EÉ]|NATIONALITY|EXPIR[EÉ]|EXPIRY|D[EÉ]LIVR[EÉ]|ISSUE)$",
        re.IGNORECASE,
    )

    for idx, line in enumerate(lines):
        upper_line = re.sub(r"\s+", " ", line.upper().strip())

        for pat in label_patterns:
            # 1. Valeur sur la même ligne après ':' ou '='
            m = re.search(rf"{pat}\s*[:=]\s*([A-ZÀ-ÿ0-9'’ -]{{2,}})$", upper_line)
            if m:
                val = m.group(1).strip(" :.-")
                if val and val.upper() not in STOP_WORDS and not label_line_re.match(val):
                    return val

            # 2. Label détecté : cherche la valeur sur les lignes suivantes (jusqu'à +4 pour sauter les sous-labels)
            if re.search(rf"(?:^|[/\s]){pat}", upper_line):
                for offset in range(1, 5):
                    if idx + offset >= len(lines):
                        break
                    candidate = re.sub(r"\s+", " ", lines[idx + offset].strip(" :.-").upper())
                    if not candidate or len(candidate) < 2 or "<" in candidate:
                        continue
                    if candidate in STOP_WORDS or label_line_re.match(candidate):
                        continue
                    # Ignore les lignes contenant des chiffres (dates, numéros de document)
                    if any(ch.isdigit() for ch in candidate):
                        continue
                    return candidate
    return None


def _reconcile_name(mrz_val: str | None, recto_val: str | None) -> str | None:
    """Privilégie l'orthographe du recto (ex: SOH-TCHOUDA) si elle correspond à la MRZ (SOHKTCHOUDA)."""
    if not mrz_val:
        return recto_val
    if not recto_val:
        return mrz_val
    ratio = SequenceMatcher(
        None,
        mrz_val.replace(" ", ""),
        recto_val.replace("-", "").replace(" ", ""),
    ).ratio()
    return recto_val if ratio >= 0.80 else mrz_val


class DocumentParser:
    def extract_structured_data(self, ocr_lines: list[dict[str, Any]]) -> dict[str, Any]:
        raw_texts = [str(item.get("text", "")).strip() for item in ocr_lines if item.get("text")]

        recto_last_name = _extract_after_label(
            raw_texts,
            [r"NOM", r"SURNAME", r"SUMAME"],
        )
        recto_first_name = _extract_after_label(
            raw_texts,
            [r"PR[EÉÈ0]NOMS?(?:GIVEN|[/\s:]|$)", r"GIVEN\s*NAMES?", r"GIVENNAMES?",],
        )

        # 1. Recherche des lignes MRZ TD1
        td1_parsed = self._find_and_parse_td1(raw_texts)
        if td1_parsed:
            td1_parsed["last_name"] = _reconcile_name(td1_parsed.get("last_name"), recto_last_name)
            td1_parsed["first_name"] = _reconcile_name(td1_parsed.get("first_name"), recto_first_name)
            return td1_parsed

        # 2. Recherche des lignes MRZ TD3 (Passeports)
        td3_parsed = self._find_and_parse_td3(raw_texts)
        if td3_parsed:
            td3_parsed["last_name"] = _reconcile_name(td3_parsed.get("last_name"), recto_last_name)
            td3_parsed["first_name"] = _reconcile_name(td3_parsed.get("first_name"), recto_first_name)
            return td3_parsed

        # 3. Fallback contextuel (recto/verso)
        return self._parse_fallback_text(raw_texts, recto_last_name, recto_first_name)

    def _find_and_parse_td3(self, raw_texts: list[str]) -> dict[str, Any] | None:
        line1: str | None = None
        line2: str | None = None

        for raw in raw_texts:
            if "/" in raw or " " in raw:
                continue
            c = _clean_mrz_line(raw)
            if len(c) < 20:
                continue

            if not line1 and re.match(r"^P[<A-Z0-9][A-Z]{3}[A-Z<]+", c):
                line1 = c[:44].ljust(44, "<")
                continue

            digits_c = _to_mrz_digits(c)
            if line1 and not line2 and re.match(r"^[A-Z0-9<]{9,10}[A-Z<]{3}\d{6}", digits_c):
                line2 = c[:44].ljust(44, "<")
                break

        if line1 and line2:
            return self._parse_td3([line1, line2])
        return None

    def _find_and_parse_td1(self, raw_texts: list[str]) -> dict[str, Any] | None:
        l1_match: str | None = None
        l2_match: str | None = None
        l3_match: str | None = None

        for raw in raw_texts:
            # Une vraie ligne MRZ ne contient jamais d'espaces ni de slash '/'
            if "/" in raw or " " in raw:
                continue

            c = _clean_mrz_line(raw)
            if len(c) < 18:
                continue

            if not l1_match and re.match(r"^(?:I<|ID|IP|AC)[A-Z]{3}[A-Z0-9<]{9,}", c):
                l1_match = c[:30].ljust(30, "<")
            elif not l2_match and re.match(r"^\d{6}[0-9<][MF<]\d{6}[0-9<][A-Z]{3}", _to_mrz_digits(c)):
                l2_match = c[:30].ljust(30, "<")
            elif (
                not l3_match
                and "<" in c
                and re.match(r"^[A-Z]+<[A-Z<]+$", c)
                and not c.startswith(("I<", "ID", "P<"))
            ):
                l3_match = c[:30].ljust(30, "<")

        if l1_match and l2_match and l3_match:
            return self._parse_td1([l1_match, l2_match, l3_match])
        return None

    def _parse_td1(self, lines: list[str]) -> dict[str, Any]:
        l1, l2, l3 = lines[0], lines[1], lines[2]
        doc_type = l1[0:2].replace("<", "")
        issuing_country = l1[2:5].replace("<", "")
        doc_number = l1[5:14].replace("<", "")
        doc_check = _to_mrz_digits(l1[14])
        optional_data = l1[15:30].replace("<", "")

        birth_raw = _to_mrz_digits(l2[0:6])
        birth_check = _to_mrz_digits(l2[6])
        sex = l2[7] if l2[7] in {"M", "F"} else None
        expiry_raw = _to_mrz_digits(l2[8:14])
        expiry_check = _to_mrz_digits(l2[14])
        nationality = l2[15:18].replace("<", "")

        surname, given_names = _parse_names(l3)

        valid_checks = (
            _compute_mrz_check_digit(l1[5:14]) == doc_check,
            _compute_mrz_check_digit(birth_raw) == birth_check,
            _compute_mrz_check_digit(expiry_raw) == expiry_check,
        )

        primary_doc_number = optional_data if len(optional_data) >= 8 else doc_number

        return {
            "source": "MRZ_TD1",
            "mrz_checksum_valid": all(valid_checks),
            "document_type": doc_type or "ID",
            "issuing_country": issuing_country or None,
            "document_number": primary_doc_number or None,
            "last_name": surname,
            "first_name": given_names,
            "birth_date": _format_mrz_date(birth_raw, is_expiry=False),
            "expiry_date": _format_mrz_date(expiry_raw, is_expiry=True),
            "sex": sex,
            "nationality": nationality or None,
        }

    def _parse_td3(self, lines: list[str]) -> dict[str, Any]:
        l1, l2 = lines[0], lines[1]
        doc_type = l1[0:2].replace("<", "")
        issuing_country = l1[2:5].replace("<", "")
        surname, given_names = _parse_names(l1[5:44])

        doc_number = l2[0:9].replace("<", "")
        doc_check = _to_mrz_digits(l2[9])
        nationality = l2[10:13].replace("<", "")
        birth_raw = _to_mrz_digits(l2[13:19])
        birth_check = _to_mrz_digits(l2[19])
        sex = l2[20] if l2[20] in {"M", "F"} else None
        expiry_raw = _to_mrz_digits(l2[21:27])
        expiry_check = _to_mrz_digits(l2[27])

        valid_checks = (
            _compute_mrz_check_digit(l2[0:9]) == doc_check,
            _compute_mrz_check_digit(birth_raw) == birth_check,
            _compute_mrz_check_digit(expiry_raw) == expiry_check,
        )

        return {
            "source": "MRZ_TD3",
            "mrz_checksum_valid": all(valid_checks),
            "document_type": doc_type or "P",
            "issuing_country": issuing_country or None,
            "document_number": doc_number or None,
            "last_name": surname,
            "first_name": given_names,
            "birth_date": _format_mrz_date(birth_raw, is_expiry=False),
            "expiry_date": _format_mrz_date(expiry_raw, is_expiry=True),
            "sex": sex,
            "nationality": nationality or None,
        }

    def _parse_fallback_text(
        self,
        lines: list[str],
        last_name: str | None,
        first_name: str | None,
    ) -> dict[str, Any]:
        full_text = "\n".join(lines).upper()

        doc_number = None
        for candidate in re.findall(r"\b([A-Z]{2}\d{8}|\d{9}|\d{8})\b", full_text):
            if candidate not in STOP_WORDS:
                doc_number = candidate
                break

        dates = re.findall(r"\b(\d{2}[./-]\d{2}[./-]\d{4})\b", full_text)
        sorted_dates = sorted(dates, key=lambda d: int(d[-4:])) if dates else []

        sex_match = re.search(r"(?:SEXE|SEX)\s*[:./-]?\s*\b([MF])\b", full_text)
        sex = sex_match.group(1) if sex_match else None

        issuing_country = "CMR" if "CAMEROUN" in full_text or "CAMEROON" in full_text else None
        nationality = "CMR" if "CAMEROUN" in full_text or "CAMEROON" in full_text else None

        return {
            "source": "OCR_REGEX",
            "mrz_checksum_valid": None,
            "document_type": "ID",
            "issuing_country": issuing_country,
            "document_number": doc_number,
            "dates_found_count": len(sorted_dates),  # >>> AJOUT VALIDATION EXPIRATION
            "last_name": last_name,
            "first_name": first_name,
            "birth_date": sorted_dates[0] if len(sorted_dates) >= 1 else None,
            "expiry_date": sorted_dates[-1] if len(sorted_dates) >= 2 else None,
            "sex": sex,
            "nationality": nationality,
        }


document_parser = DocumentParser()
