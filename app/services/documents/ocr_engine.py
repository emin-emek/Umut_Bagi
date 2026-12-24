import abc
import math
import os
import shutil
from dataclasses import dataclass, field
from typing import Dict, Iterator, List, Optional, Tuple

import cv2
import numpy as np
import pytesseract
from flask import current_app
from pytesseract import Output

from app.services.documents.preprocessing import PreprocessedPage


@dataclass
class OCRWord:
    text: str
    confidence: float
    bbox: Tuple[int, int, int, int]
    page_index: int = 0


@dataclass
class OCRResult:
    full_text: str
    words: List[OCRWord] = field(default_factory=list)
    avg_confidence: float = 0.0
    engine_name: str = "tesseract"
    language: str = "tur+eng"
    used_embedded_text: bool = False
    orientation_angle: int = 0
    page_texts: List[str] = field(default_factory=list)


class OCREngine(abc.ABC):
    """Yerel OCR motorları için ortak soyut arayüz (Tesseract / PaddleOCR)."""

    name: str = "base"

    @abc.abstractmethod
    def is_available(self) -> bool:
        raise NotImplementedError

    @abc.abstractmethod
    def recognize_pages(self, pages: List[PreprocessedPage]) -> OCRResult:
        raise NotImplementedError


def _resolve_tesseract_cmd() -> Optional[str]:
    configured = ""
    try:
        configured = (current_app.config.get("TESSERACT_CMD") or "").strip()
    except RuntimeError:
        configured = (os.environ.get("TESSERACT_CMD") or "").strip()

    if configured and os.path.isfile(configured):
        return configured

    in_path = shutil.which("tesseract")
    if in_path:
        return in_path

    candidates = [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
        os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe"),
        "/usr/bin/tesseract",
        "/usr/local/bin/tesseract",
    ]
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def _resolve_tessdata_dir() -> Optional[str]:
    configured = ""
    instance_dir = ""
    try:
        configured = (current_app.config.get("TESSDATA_DIR") or "").strip()
        instance_dir = os.path.join(current_app.instance_path, "tessdata")
    except RuntimeError:
        configured = (os.environ.get("TESSDATA_DIR") or "").strip()

    project_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..", ".."))
    candidates = [
        configured,
        instance_dir,
        os.path.join(project_root, "instance", "tessdata"),
        r"C:\Program Files\Tesseract-OCR\tessdata",
        "/usr/share/tesseract-ocr/5/tessdata",
        "/usr/share/tesseract-ocr/4.00/tessdata",
        "/usr/share/tessdata",
    ]
    for directory in candidates:
        if directory and os.path.isfile(os.path.join(directory, "tur.traineddata")):
            return directory
    return None


def _rotate_90(img: np.ndarray, angle: int) -> np.ndarray:
    if angle == 90:
        return cv2.rotate(img, cv2.ROTATE_90_CLOCKWISE)
    if angle == 180:
        return cv2.rotate(img, cv2.ROTATE_180)
    if angle == 270:
        return cv2.rotate(img, cv2.ROTATE_90_COUNTERCLOCKWISE)
    return img


class TesseractOCREngine(OCREngine):
    """
    Türkçe dil verisi (tur.traineddata) destekli yerel Tesseract OCR motoru.
    Hiçbir belge içeriğini üçüncü taraf harici servislere göndermez.
    """

    name = "tesseract"

    def __init__(self, language: str = "tur+eng"):
        self.requested_language = language
        self.tesseract_cmd = _resolve_tesseract_cmd()
        self.tessdata_dir = _resolve_tessdata_dir()
        if self.tesseract_cmd:
            pytesseract.pytesseract.tesseract_cmd = self.tesseract_cmd
        if self.tessdata_dir:
            os.environ["TESSDATA_PREFIX"] = self.tessdata_dir

    def is_available(self) -> bool:
        return bool(self.tesseract_cmd and os.path.isfile(self.tesseract_cmd))

    def has_turkish_data(self) -> bool:
        return bool(self.tessdata_dir and os.path.isfile(os.path.join(self.tessdata_dir, "tur.traineddata")))

    def _build_config(self, psm: int = 6) -> str:
        if self.tessdata_dir:
            os.environ["TESSDATA_PREFIX"] = self.tessdata_dir
        return f"--oem 3 --psm {psm}"

    def _effective_language(self) -> str:
        if self.has_turkish_data():
            eng_path = os.path.join(self.tessdata_dir, "eng.traineddata")
            if os.path.isfile(eng_path):
                return self.requested_language
            return "tur"
        return "eng"

    def _run_image_ocr(
        self, image: np.ndarray, page_index: int, psm: int = 6
    ) -> Tuple[str, List[OCRWord], float]:
        lang = self._effective_language()
        config = self._build_config(psm=psm)
        data = pytesseract.image_to_data(
            image,
            lang=lang,
            config=config,
            output_type=Output.DICT,
        )

        words: List[OCRWord] = []
        line_groups: Dict[Tuple[int, int, int], List[str]] = {}
        n_items = len(data.get("text", []))

        for i in range(n_items):
            raw_text = (data["text"][i] or "").strip()
            if not raw_text:
                continue
            try:
                conf_raw = float(data["conf"][i])
            except (ValueError, TypeError):
                conf_raw = -1.0
            if conf_raw < 0:
                continue

            conf = max(0.0, min(1.0, conf_raw / 100.0))
            bbox = (
                int(data["left"][i]),
                int(data["top"][i]),
                int(data["width"][i]),
                int(data["height"][i]),
            )
            words.append(OCRWord(text=raw_text, confidence=conf, bbox=bbox, page_index=page_index))

            key = (int(data["block_num"][i]), int(data["par_num"][i]), int(data["line_num"][i]))
            line_groups.setdefault(key, []).append(raw_text)

        lines = [" ".join(tokens) for _, tokens in sorted(line_groups.items())]
        full_text = "\n".join(lines).strip()

        if not words:
            return full_text, [], 0.0

        # Uzun kelimelere hafifçe daha yüksek ağırlık vererek güven skoru hesapla
        total_weight = sum(max(1, len(w.text)) for w in words)
        weighted_conf = sum(w.confidence * max(1, len(w.text)) for w in words) / max(1, total_weight)
        return full_text, words, round(weighted_conf, 4)

    def _score_pass(self, words: List[OCRWord], avg_conf: float) -> float:
        meaningful = [w for w in words if len(w.text) >= 2 and any(ch.isalnum() for ch in w.text)]
        if not meaningful:
            return 0.0
        return avg_conf * math.sqrt(len(meaningful))

    def recognize_page(self, page: PreprocessedPage) -> Tuple[str, List[OCRWord], float, bool, int]:
        # PDF'de temiz gömülü metin katmanı varsa doğrudan yüksek güvenle kullan
        if page.embedded_text and len(page.embedded_text.strip()) >= 25:
            tokens = page.embedded_text.split()
            words = [
                OCRWord(text=tok, confidence=0.98, bbox=(0, 0, 0, 0), page_index=page.page_index)
                for tok in tokens
            ]
            return page.embedded_text.strip(), words, 0.98, True, 0

        if not self.is_available():
            raise RuntimeError("Yerel Tesseract OCR motoru kurulu veya erişilebilir değil.")

        # 1. Geçiş: İyileştirilmiş gri tonlama
        best_text, best_words, best_conf = self._run_image_ocr(page.enhanced_gray, page.page_index, psm=6)
        best_score = self._score_pass(best_words, best_conf)
        best_angle = 0

        # 2. Geçiş: Güven düşükse veya kelime azsa adaptif eşiklenmiş görüntüde dene
        if best_conf < 0.78 or len(best_words) < 8:
            bin_text, bin_words, bin_conf = self._run_image_ocr(page.binarized, page.page_index, psm=6)
            bin_score = self._score_pass(bin_words, bin_conf)
            if bin_score > best_score * 1.03:
                best_text, best_words, best_conf, best_score = bin_text, bin_words, bin_conf, bin_score

        # 3. Geçiş: Görüntü kalitesi okunabilir ancak çok az metin çıktıysa 90/180/270 derece yön kontrolü yap
        if page.quality.is_readable and (best_conf < 0.55 or len(best_words) < 5):
            for angle in (90, 180, 270):
                rotated = _rotate_90(page.enhanced_gray, angle)
                r_text, r_words, r_conf = self._run_image_ocr(rotated, page.page_index, psm=6)
                r_score = self._score_pass(r_words, r_conf)
                if r_score > best_score * 1.25 and r_conf >= 0.55:
                    best_text, best_words, best_conf, best_score = r_text, r_words, r_conf, r_score
                    best_angle = angle

        return best_text, best_words, best_conf, False, best_angle

    def reread_images(self, pages: List[PreprocessedPage], angle: int = 0) -> Iterator[str]:
        """Sayfaları, PDF'in içindeki metne bakmadan ve farklı yerleşim varsayımlarıyla yeniden okur."""
        if not self.is_available():
            return
        for page in pages:
            for image, psm in ((page.enhanced_gray, 6), (page.enhanced_gray, 11), (page.binarized, 4)):
                yield self._run_image_ocr(_rotate_90(image, angle), page.page_index, psm=psm)[0]

    def recognize_pages(self, pages: List[PreprocessedPage]) -> OCRResult:
        all_words: List[OCRWord] = []
        page_texts: List[str] = []
        used_embedded = False
        detected_angle = 0

        for page in pages:
            text, words, _conf, is_emb, angle = self.recognize_page(page)
            page_texts.append(text)
            all_words.extend(words)
            if is_emb:
                used_embedded = True
            if angle != 0 and detected_angle == 0:
                detected_angle = angle

        combined_text = "\n\n".join(t for t in page_texts if t).strip()
        if all_words:
            total_weight = sum(max(1, len(w.text)) for w in all_words)
            avg_conf = sum(w.confidence * max(1, len(w.text)) for w in all_words) / max(1, total_weight)
        else:
            avg_conf = 0.0

        return OCRResult(
            full_text=combined_text,
            words=all_words,
            avg_confidence=round(avg_conf, 4),
            engine_name=self.name,
            language=self._effective_language(),
            used_embedded_text=used_embedded,
            orientation_angle=detected_angle,
            page_texts=page_texts,
        )


class PaddleOCREngine(OCREngine):
    """
    Alternatif açık kaynak PaddleOCR adaptörü (opsiyonel bağımlılık).
    Kuruluysa gerçekçi test görselleriyle Tesseract karşılaştırması için kullanılabilir.
    """

    name = "paddleocr"

    def __init__(self, lang: str = "tr"):
        self.lang = lang
        self._ocr = None

    def is_available(self) -> bool:
        try:
            import paddleocr  # noqa: F401
            return True
        except ImportError:
            return False

    def _get_engine(self):
        if self._ocr is None:
            from paddleocr import PaddleOCR

            self._ocr = PaddleOCR(use_angle_cls=True, lang=self.lang, show_log=False)
        return self._ocr

    def recognize_pages(self, pages: List[PreprocessedPage]) -> OCRResult:
        if not self.is_available():
            raise RuntimeError("PaddleOCR kurulu değil (opsiyonel bağımlılık).")

        engine = self._get_engine()
        all_words: List[OCRWord] = []
        page_texts: List[str] = []

        for page in pages:
            if page.embedded_text and len(page.embedded_text.strip()) >= 25:
                tokens = page.embedded_text.split()
                all_words.extend(
                    OCRWord(text=t, confidence=0.98, bbox=(0, 0, 0, 0), page_index=page.page_index)
                    for t in tokens
                )
                page_texts.append(page.embedded_text.strip())
                continue

            res = engine.ocr(page.aligned_rgb, cls=True) or []
            lines: List[str] = []
            for block in res:
                if not block:
                    continue
                for item in block:
                    box, (text, conf) = item[0], item[1]
                    cleaned = (text or "").strip()
                    if not cleaned:
                        continue
                    xs = [int(p[0]) for p in box]
                    ys = [int(p[1]) for p in box]
                    bbox = (min(xs), min(ys), max(xs) - min(xs), max(ys) - min(ys))
                    lines.append(cleaned)
                    all_words.append(
                        OCRWord(
                            text=cleaned,
                            confidence=max(0.0, min(1.0, float(conf))),
                            bbox=bbox,
                            page_index=page.page_index,
                        )
                    )
            page_texts.append("\n".join(lines).strip())

        combined_text = "\n\n".join(t for t in page_texts if t).strip()
        avg_conf = (
            sum(w.confidence for w in all_words) / len(all_words) if all_words else 0.0
        )
        return OCRResult(
            full_text=combined_text,
            words=all_words,
            avg_confidence=round(avg_conf, 4),
            engine_name=self.name,
            language=self.lang,
            used_embedded_text=False,
            page_texts=page_texts,
        )


def get_default_ocr_engine() -> OCREngine:
    """Varsayılan yerel OCR motorunu döndürür."""
    return TesseractOCREngine(language="tur+eng")
