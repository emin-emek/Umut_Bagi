import abc
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from flask import current_app

from app.services.documents.ocr_engine import OCRResult
from app.services.documents.preprocessing import PreprocessedPage

DOCUMENT_CLASSES = (
    "TC_ID_FRONT",
    "TC_ID_BACK",
    "DISABILITY_REPORT",
    "PASSPORT",
    "DRIVER_LICENSE",
    "OTHER_DOCUMENT",
    "UNKNOWN",
    "UNREADABLE",
)

SUPPORTED_TARGET_CLASSES = (
    "TC_ID_FRONT",
    "TC_ID_BACK",
    "DISABILITY_REPORT",
    "PASSPORT",
    "DRIVER_LICENSE",
)

SLOT_EXPECTED_CLASS = {
    "id_front": "TC_ID_FRONT",
    "id_back": "TC_ID_BACK",
    "disability_report": "DISABILITY_REPORT",
}


@dataclass
class ClassificationResult:
    predicted_class: str
    confidence: float
    confidence_tier: str  # 'high', 'medium', 'low'
    class_scores: Dict[str, float] = field(default_factory=dict)
    reasons: List[str] = field(default_factory=list)
    requires_manual_review: bool = False


class VisualClassifierBackend(abc.ABC):
    """
    İleride MobileNetV3 / EfficientNet gibi önceden eğitilmiş görsel sınıflandırma
    modellerinin hibrit sınıflandırıcıya entegrasyonu için soyut arayüz.
    """

    @abc.abstractmethod
    def predict_probabilities(self, pages: List[PreprocessedPage]) -> Dict[str, float]:
        raise NotImplementedError


_TR_FOLD_TABLE = str.maketrans(
    {
        "İ": "i",
        "I": "i",
        "ı": "i",
        "Ş": "s",
        "ş": "s",
        "Ğ": "g",
        "ğ": "g",
        "Ü": "u",
        "ü": "u",
        "Ö": "o",
        "ö": "o",
        "Ç": "c",
        "ç": "c",
    }
)


def normalize_for_matching(text: str) -> str:
    """Türkçe karakterleri koruyarak OCR gürültüsüne dayanıklı küçük harfli form üretir."""
    if not text:
        return ""
    folded = text.translate(_TR_FOLD_TABLE).lower()
    folded = re.sub(r"\s+", " ", folded).strip()
    return folded


def get_confidence_thresholds() -> Tuple[float, float]:
    """Yapılandırılabilir yüksek ve orta güven eşiklerini döndürür."""
    try:
        high = float(current_app.config.get("DOC_CLASSIFIER_HIGH_THRESHOLD", 0.90))
        medium = float(current_app.config.get("DOC_CLASSIFIER_MEDIUM_THRESHOLD", 0.70))
    except RuntimeError:
        high, medium = 0.90, 0.70
    return high, medium


def confidence_tier_for(score: float) -> str:
    high, medium = get_confidence_thresholds()
    if score >= high:
        return "high"
    if score >= medium:
        return "medium"
    return "low"


# Her belge sınıfı için (anahtar ifade, ağırlık) kuralları
_TC_FRONT_MARKERS = [
    ("turkiye cumhuriyeti kimlik karti", 0.34),
    ("republic of turkey identity card", 0.28),
    ("kimlik karti", 0.22),
    ("t.c. kimlik no", 0.22),
    ("tc kimlik no", 0.20),
    ("tr identity no", 0.18),
    ("soyadi", 0.14),
    ("surname", 0.10),
    ("adi", 0.08),
    ("given name", 0.10),
    ("dogum tarihi", 0.14),
    ("date of birth", 0.10),
    ("seri no", 0.10),
    ("son gecerlilik", 0.10),
    ("uyrugu", 0.06),
]

_TC_BACK_MARKERS = [
    ("anne adi", 0.28),
    ("mother", 0.14),
    ("baba adi", 0.28),
    ("father", 0.14),
    ("veren makam", 0.24),
    ("issued by", 0.12),
    ("icisleri bakanligi", 0.16),
    ("nufus ve vatandaslik", 0.16),
    ("t.c. icisleri", 0.14),
]

_DISABILITY_REPORT_MARKERS = [
    ("engelli saglik kurulu raporu", 0.44),
    ("eriskinler icin engellilik", 0.40),
    ("engellilik degerlendirmesi", 0.34),
    ("cocuklar icin ozel gereksinim", 0.36),
    ("cozger", 0.26),
    ("saglik kurulu raporu", 0.34),
    ("engel orani", 0.26),
    ("engellilik orani", 0.26),
    ("tum vucut fonksiyon", 0.24),
    ("rapor numarasi", 0.16),
    ("rapor no", 0.14),
    ("rapor tarihi", 0.16),
    ("gecerlilik suresi", 0.14),
    ("bashekim", 0.12),
    ("hastanesi", 0.10),
    ("e-rapor", 0.18),
    ("saglik bakanligi", 0.12),
    ("bagimlilik", 0.12),
    ("surekli", 0.06),
    ("sureli", 0.06),
]

_PASSPORT_MARKERS = [
    ("pasaport", 0.36),
    ("passport", 0.32),
    ("pasaport no", 0.24),
    ("passport no", 0.22),
    ("verilis tarihi", 0.14),
    ("date of issue", 0.12),
    ("gecerlilik tarihi", 0.12),
    ("date of expiry", 0.12),
    ("ulke kodu", 0.14),
    ("country code", 0.12),
    ("makam", 0.08),
    ("authority", 0.10),
    ("turkiye cumhuriyeti", 0.08),
]

_DRIVER_LICENSE_MARKERS = [
    ("surucu belgesi", 0.44),
    ("driving licence", 0.38),
    ("driving license", 0.36),
    ("surucu sinif", 0.20),
    ("4a.", 0.14),
    ("4b.", 0.14),
    ("4c.", 0.14),
    ("4d.", 0.14),
    ("10.", 0.06),
    ("11.", 0.06),
    ("12.", 0.06),
    ("emniyet genel", 0.10),
]

_GENERIC_DOCUMENT_MARKERS = [
    "fatura",
    "makbuz",
    "sozlesme",
    "dilekce",
    "ikametgah",
    "yerlesim yeri",
    "diploma",
    "transkript",
    "ogrenci belgesi",
    "vergi levhasi",
    "banka dekont",
    "dekont",
    "toplam tutar",
    "kdv",
    "sayin",
    "mudurlugu",
    "universitesi",
    "belge no",
    "evrak",
    "tarih:",
    "imza",
    "onay",
    "barkod",
    "adres",
    "invoice",
    "receipt",
    "certificate",
    "contract",
]

_ID_MRZ_RE = re.compile(r"[i1l][<c]tur[a-z0-9<]{5,}", re.IGNORECASE)
_PASSPORT_MRZ_RE = re.compile(r"p[<c]tur[a-z0-9<]{5,}", re.IGNORECASE)
_ANY_MRZ_RE = re.compile(r"[a-z0-9]{2,}<{2,}[a-z0-9<]{4,}", re.IGNORECASE)
_TC_11_RE = re.compile(r"\b[1-9]\d{10}\b")


def _score_markers(folded_text: str, markers: List[Tuple[str, float]]) -> Tuple[float, List[str]]:
    score = 0.0
    matched: List[str] = []
    for phrase, weight in markers:
        if phrase in folded_text:
            score += weight
            matched.append(phrase)
    return score, matched


class HybridDocumentClassifier:
    """
    Görsel yerleşim özellikleri + OCR metin/şablon kuralları (+ opsiyonel görsel model)
    kullanan 8 sınıflı belge sınıflandırıcısı.
    """

    def __init__(self, visual_backend: Optional[VisualClassifierBackend] = None):
        self.visual_backend = visual_backend

    def classify(
        self,
        pages: List[PreprocessedPage],
        ocr_result: OCRResult,
        is_pdf: bool = False,
    ) -> ClassificationResult:
        if not pages:
            return ClassificationResult(
                predicted_class="UNKNOWN",
                confidence=0.0,
                confidence_tier="low",
                reasons=["no_pages"],
                requires_manual_review=True,
            )

        primary = pages[0]
        quality = primary.quality
        visual = primary.visual
        folded = normalize_for_matching(ocr_result.full_text)
        raw_upper = (ocr_result.full_text or "").upper()
        meaningful_words = [
            w for w in ocr_result.words if len(w.text) >= 2 and any(c.isalnum() for c in w.text)
        ]
        word_count = len(meaningful_words)
        ocr_conf = float(ocr_result.avg_confidence or 0.0)

        reasons: List[str] = []

        # 1) Her bir hedef belge sınıfı için metinsel + görsel puan hesapla
        scores: Dict[str, float] = {cls: 0.0 for cls in SUPPORTED_TARGET_CLASSES}

        tc_front_s, tc_front_m = _score_markers(folded, _TC_FRONT_MARKERS)
        tc_back_s, tc_back_m = _score_markers(folded, _TC_BACK_MARKERS)
        report_s, report_m = _score_markers(folded, _DISABILITY_REPORT_MARKERS)
        passport_s, passport_m = _score_markers(folded, _PASSPORT_MARKERS)
        driver_s, driver_m = _score_markers(folded, _DRIVER_LICENSE_MARKERS)

        # MRZ ve yapısal şablon ipuçları
        has_id_mrz = bool(_ID_MRZ_RE.search(raw_upper))
        has_passport_mrz = bool(_PASSPORT_MRZ_RE.search(raw_upper))
        has_any_mrz = bool(_ANY_MRZ_RE.search(raw_upper))
        has_tc_11 = bool(_TC_11_RE.search(ocr_result.full_text or ""))

        if has_id_mrz:
            tc_back_s += 0.45
            tc_back_m.append("mrz:I<TUR")
        elif has_any_mrz and not has_passport_mrz and (visual.is_card_ratio or tc_back_s > 0.15):
            tc_back_s += 0.25
            tc_back_m.append("mrz:generic")

        if has_passport_mrz:
            passport_s += 0.48
            passport_m.append("mrz:P<TUR")

        if has_tc_11:
            tc_front_s += 0.12
            report_s += 0.08

        # Görsel oran ve yerleşim katkıları
        if visual.is_card_ratio and not is_pdf:
            if tc_front_s >= 0.22:
                tc_front_s += 0.10
            if tc_back_s >= 0.22:
                tc_back_s += 0.10
            if driver_s >= 0.22:
                driver_s += 0.10
            if visual.bottom_band_density > 0.03 and tc_back_s >= 0.20:
                tc_back_s += 0.05

        if (visual.is_a4_ratio or is_pdf or len(pages) > 1) and report_s >= 0.24:
            report_s += 0.10

        # Ön / arka yüz karşılıklı dışlama cezaları
        if has_id_mrz or ("anne adi" in folded and "baba adi" in folded):
            tc_front_s = max(0.0, tc_front_s - 0.35)
        if "turkiye cumhuriyeti kimlik karti" in folded and not has_id_mrz and "anne adi" not in folded:
            tc_back_s = max(0.0, tc_back_s - 0.30)
        if "surucu belgesi" in folded or "driving licence" in folded:
            tc_front_s = max(0.0, tc_front_s - 0.30)
        if "pasaport" in folded or "passport" in folded or has_passport_mrz:
            tc_front_s = max(0.0, tc_front_s - 0.25)
            tc_back_s = max(0.0, tc_back_s - 0.25)

        scores["TC_ID_FRONT"] = min(1.0, tc_front_s)
        scores["TC_ID_BACK"] = min(1.0, tc_back_s)
        scores["DISABILITY_REPORT"] = min(1.0, report_s)
        scores["PASSPORT"] = min(1.0, passport_s)
        scores["DRIVER_LICENSE"] = min(1.0, driver_s)

        # Opsiyonel önceden eğitilmiş görsel model (MobileNetV3 / EfficientNet) harmanlama
        if self.visual_backend is not None:
            try:
                vis_probs = self.visual_backend.predict_probabilities(pages)
                for cls in SUPPORTED_TARGET_CLASSES:
                    if cls in vis_probs:
                        scores[cls] = min(1.0, 0.72 * scores[cls] + 0.28 * float(vis_probs[cls]))
            except Exception:
                reasons.append("visual_backend_skipped")

        sorted_targets = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        best_target, best_target_score = sorted_targets[0]
        second_target_score = sorted_targets[1][1] if len(sorted_targets) > 1 else 0.0

        generic_hits = [m for m in _GENERIC_DOCUMENT_MARKERS if m in folded]

        # 2) UNREADABLE kontrolü:
        # Belge olduğu anlaşılıyor (yerleşim/oran/PDF/kısmi belge ipuçları) ancak görüntü kalitesi
        # veya OCR güveni metinlerin güvenilir okunmasına izin vermiyorsa UNREADABLE olarak işaretle.
        has_doc_signal = (
            visual.has_document_layout
            or is_pdf
            or best_target_score >= 0.18
            or len(generic_hits) >= 1
            or (visual.is_card_ratio and (visual.white_bg_ratio >= 0.15 or ("too_dark" in quality.issues and visual.color_saturation_mean < 0.25)))
            or (visual.is_a4_ratio and (visual.white_bg_ratio >= 0.25 or ("too_dark" in quality.issues and visual.color_saturation_mean < 0.25)))
        )
        severely_degraded_image = (not quality.is_readable) and (not ocr_result.used_embedded_text)
        ocr_failed_to_read = (word_count < 4 or ocr_conf < 0.38) and (not ocr_result.used_embedded_text)

        if severely_degraded_image and has_doc_signal:
            # Görüntü kalitesi kritik eşiklerin altındaysa (çok bulanık, çok karanlık, çok düşük çözünürlük)
            # belge olsa bile okunamaz kabul edilir
            fatal_quality = any(
                iss in quality.issues
                for iss in ("severely_blurred", "low_resolution", "too_dark", "overexposed", "low_contrast")
            )
            if ocr_failed_to_read or fatal_quality:
                reasons.extend(quality.issues)
                reasons.append("document_unreadable_quality")
                unreadable_conf = min(0.96, max(0.75, 1.0 - quality.quality_score * 0.35))
                return ClassificationResult(
                    predicted_class="UNREADABLE",
                    confidence=round(unreadable_conf, 4),
                    confidence_tier=confidence_tier_for(unreadable_conf),
                    class_scores={**{k: round(v, 4) for k, v in scores.items()}, "UNREADABLE": round(unreadable_conf, 4)},
                    reasons=reasons,
                    requires_manual_review=True,
                )

        if has_doc_signal and ocr_failed_to_read and quality.quality_score < 0.72:
            reasons.extend(quality.issues or ["low_ocr_confidence"])
            reasons.append("document_unreadable_ocr")
            unreadable_conf = round(min(0.92, max(0.70, 0.90 - ocr_conf * 0.4)), 4)
            return ClassificationResult(
                predicted_class="UNREADABLE",
                confidence=unreadable_conf,
                confidence_tier=confidence_tier_for(unreadable_conf),
                class_scores={**{k: round(v, 4) for k, v in scores.items()}, "UNREADABLE": unreadable_conf},
                reasons=reasons,
                requires_manual_review=True,
            )

        # 3) Desteklenen 5 sınıftan biri güçlü eşleşme veriyorsa
        if best_target_score >= 0.42:
            margin = best_target_score - second_target_score
            # Güven skorunu metin kanıtı, sınıf ayrımı ve OCR/görüntü kalitesine göre kalibre et
            ocr_factor = 0.80 + 0.20 * min(1.0, ocr_conf / 0.85) if ocr_conf > 0 else 0.75
            margin_bonus = min(0.08, margin * 0.15)
            calibrated = min(0.99, max(0.0, best_target_score * ocr_factor + margin_bonus))
            if best_target_score >= 0.75 and margin >= 0.35 and (ocr_conf >= 0.65 or ocr_result.used_embedded_text):
                calibrated = max(calibrated, 0.92)
            calibrated = round(calibrated, 4)
            tier = confidence_tier_for(calibrated)

            marker_map = {
                "TC_ID_FRONT": tc_front_m,
                "TC_ID_BACK": tc_back_m,
                "DISABILITY_REPORT": report_m,
                "PASSPORT": passport_m,
                "DRIVER_LICENSE": driver_m,
            }
            reasons.extend(marker_map.get(best_target, [])[:6])
            return ClassificationResult(
                predicted_class=best_target,
                confidence=calibrated,
                confidence_tier=tier,
                class_scores={k: round(v, 4) for k, v in scores.items()},
                reasons=reasons,
                requires_manual_review=(tier != "high"),
            )

        # 4) OTHER_DOCUMENT vs UNKNOWN ayrımı
        # Belge olduğu anlaşılıyor (genel belge kelimeleri VEYA belge yerleşimi + yeterli okunabilir metin)
        is_other_document = (
            len(generic_hits) >= 2
            or (len(generic_hits) >= 1 and word_count >= 5 and ocr_conf >= 0.45)
            or (visual.has_document_layout and word_count >= 8 and ocr_conf >= 0.50)
            or (is_pdf and word_count >= 6)
        )
        if is_other_document:
            other_conf = min(
                0.96,
                0.68 + 0.07 * min(3, len(generic_hits)) + (0.08 if visual.has_document_layout else 0.0),
            )
            other_conf = round(other_conf, 4)
            reasons.append("non_supported_document_detected")
            reasons.extend(generic_hits[:4])
            return ClassificationResult(
                predicted_class="OTHER_DOCUMENT",
                confidence=other_conf,
                confidence_tier=confidence_tier_for(other_conf),
                class_scores={**{k: round(v, 4) for k, v in scores.items()}, "OTHER_DOCUMENT": other_conf},
                reasons=reasons,
                requires_manual_review=True,
            )

        # 5) UNKNOWN: Belge olduğu dahi güvenilir şekilde belirlenemeyen / ilgisiz görsel
        reasons.append("insufficient_document_features")
        if not visual.has_document_layout and word_count < 4:
            unknown_conf = 0.88 if quality.is_readable else 0.62
        else:
            unknown_conf = 0.58
        unknown_conf = round(unknown_conf, 4)
        return ClassificationResult(
            predicted_class="UNKNOWN",
            confidence=unknown_conf,
            confidence_tier=confidence_tier_for(unknown_conf),
            class_scores={**{k: round(v, 4) for k, v in scores.items()}, "UNKNOWN": unknown_conf},
            reasons=reasons,
            requires_manual_review=True,
        )
