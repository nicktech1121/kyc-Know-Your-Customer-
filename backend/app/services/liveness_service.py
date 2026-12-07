import os
from pathlib import Path
from typing import Any, Literal

import cv2
import numpy as np

from app.services.face_service import _get_face_app

ChallengeAction = Literal["turn_left", "turn_right"]

DEFAULT_MODEL_PATH = (
    Path(__file__).resolve().parents[2] / "models" / "2.7_80x80_MiniFASNetV2.onnx"
)


def extract_yaw_degrees(face: Any) -> float | None:
    """
    Extrait l'angle de rotation horizontale (yaw) en degrés depuis un objet Face InsightFace.
    """
    pose = getattr(face, "pose", None)
    if pose is not None and len(pose) >= 2:
        return float(pose[1])

    kps = getattr(face, "kps", None)
    if kps is not None and len(kps) >= 3:
        left_eye, right_eye, nose = kps[0], kps[1], kps[2]
        eye_center_x = 0.5 * (float(left_eye[0]) + float(right_eye[0]))
        eye_span = max(abs(float(right_eye[0]) - float(left_eye[0])), 1.0)
        normalized_offset = (float(nose[0]) - eye_center_x) / (eye_span * 0.5)
        return float(np.clip(normalized_offset * 35.0, -60.0, 60.0))

    return None


def _softmax(logits: np.ndarray) -> np.ndarray:
    shifted = logits - np.max(logits)
    exp_vals = np.exp(shifted)
    return exp_vals / (np.sum(exp_vals) + 1e-12)


class LivenessService:
    """
    Détection de vivacité passive + active (anti-spoofing) combinant :
    - Modèle Deep Learning ONNX MiniFASNetV2 (analyse des artefacts d'écran / impression / profondeur)
    - Score de détection faciale & proportion du visage (InsightFace)
    - Analyse fréquentielle FFT 2D (détection des motifs de moiré d'écran)
    - Texture cutanée & saturation couleur
    - Vivacité active sur séquence d'images (variation 3D yaw + constance d'identité)
    """

    MIN_FACE_RATIO = 0.04
    MAX_FACE_RATIO = 0.75
    MIN_LIVENESS_SCORE = 0.55
    MIN_FAS_REAL_SCORE = 0.50

    def __init__(self) -> None:
        env_path = os.getenv("MINIFASNET_ONNX_PATH")
        self.model_path = Path(env_path) if env_path else DEFAULT_MODEL_PATH
        self.real_class_index = int(os.getenv("MINIFASNET_REAL_CLASS_INDEX", "1"))
        self.fas_scale = float(os.getenv("MINIFASNET_SCALE", "2.7"))
        self._ort_session: Any = None
        self._input_name: str | None = None
        self._model_load_attempted = False

    def _get_ort_session(self) -> Any:
        if self._model_load_attempted:
            return self._ort_session

        self._model_load_attempted = True
        if not self.model_path.exists():
            return None

        try:
            import onnxruntime as ort

            providers = ["CPUExecutionProvider"]
            if "CUDAExecutionProvider" in ort.get_available_providers():
                providers = ["CUDAExecutionProvider", "CPUExecutionProvider"]

            session = ort.InferenceSession(str(self.model_path), providers=providers)
            self._input_name = session.get_inputs()[0].name
            self._ort_session = session
        except Exception:
            self._ort_session = None

        return self._ort_session

    def _crop_scaled_bbox(
        self, img: np.ndarray, bbox: Any, scale: float, out_size: tuple[int, int] = (80, 80)
    ) -> np.ndarray:
        h, w = img.shape[:2]
        x1, y1, x2, y2 = [float(v) for v in bbox[:4]]
        box_w = max(1.0, x2 - x1)
        box_h = max(1.0, y2 - y1)
        cx = x1 + 0.5 * box_w
        cy = y1 + 0.5 * box_h

        # Élargit la zone autour du visage pour capturer le contexte (bord d'écran, cadre, cou)
        eff_scale = min(scale, max(w / box_w, h / box_h))
        new_w = box_w * eff_scale
        new_h = box_h * eff_scale

        nx1 = int(max(0, round(cx - 0.5 * new_w)))
        ny1 = int(max(0, round(cy - 0.5 * new_h)))
        nx2 = int(min(w, round(cx + 0.5 * new_w)))
        ny2 = int(min(h, round(cy + 0.5 * new_h)))

        crop = img[ny1:ny2, nx1:nx2]
        if crop.size == 0:
            crop = img
        return cv2.resize(crop, out_size, interpolation=cv2.INTER_LINEAR)

    def predict_minifasnet_score(self, img: np.ndarray, bbox: Any) -> float | None:
        """
        Retourne la probabilité (0.0 à 1.0) que le visage soit réel selon MiniFASNet ONNX,
        ou None si le modèle ONNX n'est pas disponible.
        """
        session = self._get_ort_session()
        if session is None or not self._input_name:
            return None

        patch = self._crop_scaled_bbox(img, bbox, scale=self.fas_scale, out_size=(80, 80))
        rgb = cv2.cvtColor(patch, cv2.COLOR_BGR2RGB).astype(np.float32)

        input_shape = session.get_inputs()[0].shape
        # Détecte NHWC (ex. [1, 80, 80, 3]) vs NCHW (ex. [1, 3, 80, 80])
        if len(input_shape) == 4 and input_shape[-1] == 3:
            tensor = rgb[np.newaxis, :, :, :]
        else:
            tensor = np.transpose(rgb, (2, 0, 1))[np.newaxis, :, :, :]

        outputs = session.run(None, {self._input_name: tensor})
        if not outputs or len(outputs[0]) == 0:
            return None

        logits = np.asarray(outputs[0][0], dtype=np.float32).flatten()
        if logits.size == 1:
            prob = float(1.0 / (1.0 + np.exp(-logits[0])))
            return round(float(np.clip(prob, 0.0, 1.0)), 4)

        probs = _softmax(logits)
        idx = self.real_class_index if 0 <= self.real_class_index < probs.size else 0
        return round(float(np.clip(probs[idx], 0.0, 1.0)), 4)

    def check_selfie_liveness(self, selfie_path: Path) -> dict[str, Any]:
        if not selfie_path.exists():
            return {
                "is_live": False,
                "liveness_score": 0.0,
                "reasons": ["Fichier selfie introuvable"],
            }

        img = cv2.imread(str(selfie_path))
        if img is None:
            return {
                "is_live": False,
                "liveness_score": 0.0,
                "reasons": ["Image selfie illisible"],
            }

        h, w = img.shape[:2]
        img_area = float(h * w)

        app = _get_face_app()
        faces = app.get(img)
        if not faces:
            return {
                "is_live": False,
                "liveness_score": 0.0,
                "reasons": ["Aucun visage détecté sur le selfie"],
            }

        face = max(
            faces,
            key=lambda f: (f.bbox[2] - f.bbox[0]) * (f.bbox[3] - f.bbox[1]),
        )
        det_score = float(getattr(face, "det_score", 0.0))

        x1, y1, x2, y2 = [int(max(0, v)) for v in face.bbox]
        x2, y2 = min(w, x2), min(h, y2)
        face_w = max(1, x2 - x1)
        face_h = max(1, y2 - y1)
        face_ratio = (face_w * face_h) / img_area

        reasons: list[str] = []

        # 1. Proportion du visage dans le cadre
        if face_ratio < self.MIN_FACE_RATIO:
            ratio_score = 0.05
            reasons.append("Visage trop éloigné de la caméra")
        elif face_ratio > self.MAX_FACE_RATIO:
            ratio_score = 0.10
            reasons.append("Cadre trop serré (risque de présentation d'écran/photo)")
        else:
            ratio_score = 0.25

        # 2. Confiance du détecteur facial
        det_component = 0.25 * min(1.0, max(0.0, (det_score - 0.5) / 0.45))
        if det_score < 0.65:
            reasons.append("Confiance de détection faciale faible")

        face_crop = img[y1:y2, x1:x2]
        gray_crop = cv2.cvtColor(face_crop, cv2.COLOR_BGR2GRAY)

        # 3. Analyse fréquentielle FFT 2D (moiré d'écran)
        resized_gray = cv2.resize(gray_crop, (128, 128))
        f_transform = np.fft.fft2(resized_gray.astype(np.float32))
        f_shift = np.fft.fftshift(f_transform)
        magnitude = np.log1p(np.abs(f_shift))

        center = 64
        magnitude[center - 10 : center + 10, center - 10 : center + 10] = 0.0
        high_freq_peak_ratio = float(np.max(magnitude) / (np.mean(magnitude) + 1e-6))

        if high_freq_peak_ratio > 6.5:
            moire_score = 0.0
            reasons.append("Motif périodique détecté (suspicion de photo d'écran)")
        elif high_freq_peak_ratio > 5.2:
            moire_score = 0.12
        else:
            moire_score = 0.25

        # 4. Texture cutanée & saturation couleur
        lap_var = float(cv2.Laplacian(gray_crop, cv2.CV_64F).var())
        hsv_crop = cv2.cvtColor(face_crop, cv2.COLOR_BGR2HSV)
        saturation_std = float(np.std(hsv_crop[:, :, 1]))

        texture_ok = 25.0 <= lap_var <= 1800.0
        color_ok = saturation_std >= 12.0

        if not texture_ok:
            reasons.append("Texture cutanée anormale (image trop lisse ou sur-accentuée)")
        if not color_ok:
            reasons.append("Faible dynamique colorimétrique (suspicion d'impression)")

        texture_component = (0.15 if texture_ok else 0.03) + (0.10 if color_ok else 0.02)

        heuristic_score = min(
            1.0, max(0.0, ratio_score + det_component + moire_score + texture_component)
        )

        # 5. Modèle ONNX MiniFASNetV2
        fas_real_score = self.predict_minifasnet_score(img, face.bbox)
        if fas_real_score is not None:
            if fas_real_score < self.MIN_FAS_REAL_SCORE:
                reasons.append(
                    f"Anti-spoofing MiniFASNet défavorable (score réel={fas_real_score:.2f})"
                )
            # Pondération 60 % modèle ONNX MiniFASNet + 40 % heuristiques
            liveness_score = round(0.60 * fas_real_score + 0.40 * heuristic_score, 4)
            is_live = (
                liveness_score >= self.MIN_LIVENESS_SCORE
                and fas_real_score >= self.MIN_FAS_REAL_SCORE
                and len(reasons) <= 1
            )
        else:
            liveness_score = round(heuristic_score, 4)
            is_live = liveness_score >= self.MIN_LIVENESS_SCORE and len(reasons) <= 1

        return {
            "is_live": is_live,
            "liveness_score": liveness_score,
            "fas_real_score": fas_real_score,
            "face_ratio": round(face_ratio, 4),
            "det_score": round(det_score, 4),
            "moire_ratio": round(high_freq_peak_ratio, 2),
            "reasons": reasons,
        }

    def check_active_liveness_frames(
        self,
        frame_paths: list[Path],
        challenge: ChallengeAction | None = None,
        min_delta_yaw: float = 6.0,
    ) -> dict[str, Any]:
        """
        Vérifie qu'une séquence de plusieurs images (ex. 3 frames) présente un vrai
        mouvement de tête (variation d'angle yaw) tout en gardant la même identité.
        """
        if len(frame_paths) < 2:
            return {
                "active_checked": False,
                "passed": True,
                "score": 1.0,
                "yaws": [],
                "reason": "Séquence multi-frames non fournie (contrôle passif uniquement).",
            }

        app = _get_face_app()
        yaws: list[float] = []
        embeddings: list[np.ndarray] = []

        for path in frame_paths:
            if not path.exists():
                return {
                    "active_checked": True,
                    "passed": False,
                    "score": 0.0,
                    "yaws": yaws,
                    "reason": "Image de séquence introuvable.",
                }

            img = cv2.imread(str(path))
            if img is None:
                return {
                    "active_checked": True,
                    "passed": False,
                    "score": 0.0,
                    "yaws": yaws,
                    "reason": "Image de séquence illisible.",
                }

            faces = app.get(img)
            if len(faces) != 1:
                return {
                    "active_checked": True,
                    "passed": False,
                    "score": 0.0,
                    "yaws": yaws,
                    "reason": f"Un seul visage attendu par image ({len(faces)} détecté(s)).",
                }

            face = faces[0]
            yaw = extract_yaw_degrees(face)
            if yaw is None:
                return {
                    "active_checked": True,
                    "passed": False,
                    "score": 0.0,
                    "yaws": yaws,
                    "reason": "Impossible d'estimer l'orientation de la tête (yaw).",
                }

            yaws.append(yaw)
            emb = getattr(face, "embedding", None)
            if emb is not None:
                norm = np.linalg.norm(emb)
                if norm > 0:
                    embeddings.append(emb / norm)

        if len(embeddings) >= 2:
            identity_sim = float(np.dot(embeddings[0], embeddings[-1]))
            if identity_sim < 0.55:
                return {
                    "active_checked": True,
                    "passed": False,
                    "score": 0.0,
                    "yaws": [round(y, 1) for y in yaws],
                    "reason": f"Changement de personne détecté entre les images (similarité={identity_sim:.2f}).",
                }

        delta_yaw = max(yaws) - min(yaws)
        max_abs_yaw = max(abs(y) for y in yaws)
        passed = delta_yaw >= min_delta_yaw and max_abs_yaw >= (min_delta_yaw * 0.65)
        score = round(float(np.clip(delta_yaw / 14.0, 0.0, 1.0)), 4)

        return {
            "active_checked": True,
            "passed": passed,
            "score": score if passed else min(score, 0.45),
            "yaws": [round(y, 1) for y in yaws],
            "reason": (
                f"Mouvement de tête validé (amplitude yaw={delta_yaw:.1f}°, défi={challenge or 'auto'})."
                if passed
                else f"Mouvement de tête modéré ou faible (amplitude yaw={delta_yaw:.1f}°, cible>={min_delta_yaw:.1f}°)."
            ),
        }


liveness_service = LivenessService()
