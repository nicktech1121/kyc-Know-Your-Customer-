from pathlib import Path
import tempfile
import cv2
import numpy as np
from PIL import Image, ImageOps


class ImagePreprocessor:
    MAX_DIMENSION = 1800
    MIN_DIMENSION = 900
    BLUR_THRESHOLD = 60.0  # En dessous, l'image est considérée comme floue

    def prepare_for_ocr(self, source_path: Path) -> tuple[Path, dict]:
        """
        Corrige l'orientation EXIF, redimensionne, améliore le contraste (CLAHE)
        et mesure la netteté. Retourne le chemin d'un fichier temporaire prétraité
        et des métriques qualité.
        """
        # 1. Correction EXIF avec Pillow
        with Image.open(source_path) as pil_img:
            pil_img = ImageOps.exif_transpose(pil_img).convert("RGB")
            rgb_array = np.array(pil_img)

        # Conversion RGB (Pillow) -> BGR (OpenCV)
        img = cv2.cvtColor(rgb_array, cv2.COLOR_RGB2BGR)

        # 2. Mesure de netteté (variance du Laplacien sur niveaux de gris)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        blur_score = float(cv2.Laplacian(gray, cv2.CV_64F).var())
        is_blurry = blur_score < self.BLUR_THRESHOLD

        # 3. Redimensionnement proportionnel
        h, w = img.shape[:2]
        max_side = max(h, w)
        if max_side > self.MAX_DIMENSION:
            scale = self.MAX_DIMENSION / max_side
            img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
        elif max_side < self.MIN_DIMENSION and max_side > 10:
            scale = self.MIN_DIMENSION / max_side
            img = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_CUBIC)

        # 4. Débruitage léger préservant les bords (filtre bilatéral)
        img = cv2.bilateralFilter(img, d=5, sigmaColor=35, sigmaSpace=35)

        # 5. CLAHE sur le canal L (espace LAB) pour équilibrer l'éclairage
        lab = cv2.cvtColor(img, cv2.COLOR_BGR2LAB)
        l_channel, a_channel, b_channel = cv2.split(lab)
        clahe = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8))
        l_enhanced = clahe.apply(l_channel)
        enhanced_lab = cv2.merge((l_enhanced, a_channel, b_channel))
        enhanced_bgr = cv2.cvtColor(enhanced_lab, cv2.COLOR_LAB2BGR)

        # 6. Sauvegarde temporaire
        tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".png")
        tmp_path = Path(tmp.name)
        tmp.close()
        cv2.imwrite(str(tmp_path), enhanced_bgr)

        metrics = {
            "blur_score": round(blur_score, 2),
            "is_blurry": is_blurry,
            "processed_size": f"{enhanced_bgr.shape[1]}x{enhanced_bgr.shape[0]}",
        }
        return tmp_path, metrics


image_preprocessor = ImagePreprocessor()
