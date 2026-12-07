from functools import lru_cache
from pathlib import Path
from typing import Any


@lru_cache
def _get_ocr_engine():
    from rapidocr_onnxruntime import RapidOCR

    return RapidOCR()


class OcrService:
    def extract_text(self, image_path: Path) -> dict[str, Any]:
        if not image_path.exists():
            return {"raw_text": "", "lines": [], "error": "Fichier introuvable"}

        ocr = _get_ocr_engine()
        result, _ = ocr(str(image_path))

        lines: list[dict[str, Any]] = []
        texts: list[str] = []

        if result:
            for item in result:
                # Format RapidOCR : [box, text, confidence]
                if len(item) >= 3:
                    text_str = str(item[1]).strip()
                    score = float(item[2])
                    if text_str:
                        texts.append(text_str)
                        lines.append({"text": text_str, "confidence": round(score, 4)})

        return {
            "raw_text": "\n".join(texts),
            "lines": lines,
        }


ocr_service = OcrService()
