from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np


@lru_cache
def _get_face_app():
    from insightface.app import FaceAnalysis

    app = FaceAnalysis(name="buffalo_l", providers=["CPUExecutionProvider"])
    app.prepare(ctx_id=-1, det_size=(640, 640))
    return app


def _cosine_similarity(emb1: np.ndarray, emb2: np.ndarray) -> float:
    norm1 = float(np.linalg.norm(emb1))
    norm2 = float(np.linalg.norm(emb2))
    if norm1 == 0.0 or norm2 == 0.0:
        return 0.0
    return float(np.dot(emb1, emb2) / (norm1 * norm2))


class FaceService:
    def extract_primary_embedding(self, image_path: Path) -> tuple[np.ndarray | None, int, str | None]:
        img = cv2.imread(str(image_path))
        if img is None:
            return None, 0, "Impossible de lire l'image"

        app = _get_face_app()
        faces = app.get(img)
        if not faces:
            return None, 0, "Aucun visage détecté"

        # Choisir le visage avec la plus grande bounding box
        best_face = max(
            faces,
            key=lambda f: float((f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1])),
        )
        embedding = np.asarray(best_face.embedding, dtype=np.float32)
        return embedding, len(faces), None

    def compare_faces(self, id_image_path: Path, selfie_image_path: Path) -> dict[str, Any]:
        id_emb, id_faces_count, id_err = self.extract_primary_embedding(id_image_path)
        selfie_emb, selfie_faces_count, selfie_err = self.extract_primary_embedding(selfie_image_path)

        if id_emb is None or selfie_emb is None:
            return {
                "matched": False,
                "similarity": 0.0,
                "id_faces_count": id_faces_count,
                "selfie_faces_count": selfie_faces_count,
                "error": id_err or selfie_err,
            }

        similarity = _cosine_similarity(id_emb, selfie_emb)
        # Seuil standard indicatif pour embeddings ArcFace/buffalo_l à ajuster sur ton dataset
        threshold = 0.45
        return {
            "matched": similarity >= threshold,
            "similarity": round(similarity, 4),
            "threshold": threshold,
            "id_faces_count": id_faces_count,
            "selfie_faces_count": selfie_faces_count,
            "error": None,
        }


face_service = FaceService()
