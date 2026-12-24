from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from app.services.documents.classifier import (
    ClassificationResult,
    HybridDocumentClassifier,
    SLOT_EXPECTED_CLASS,
)
from app.services.documents.consistency import USER_MESSAGES, account_name_in_text
from app.services.documents.extractors import (
    build_non_pii_extraction_summary,
    extract_fields_for_class,
)
from app.services.documents.file_security import ValidatedUpload
from app.services.documents.ocr_engine import OCREngine, OCRResult, get_default_ocr_engine
from app.services.documents.preprocessing import (
    PreprocessedPage,
    load_and_preprocess_document,
)


@dataclass
class DocumentAnalysisResult:
    slot: str
    expected_class: str
    classification: ClassificationResult
    ocr: OCRResult
    quality_score: float
    quality_issues: List[str]
    extracted_fields: Dict[str, Any]
    non_pii_summary: Dict[str, Any]
    processing_status: str  # processed, wrong_document, unreadable, low_confidence
    user_message: str
    steps: List[Dict[str, str]] = field(default_factory=list)


# Ad ilk okumada bulunamazsa yeniden okunacak en fazla sayfa (kişi bilgisi ilk sayfalardadır)
_REREAD_PAGES = 2


def _find_account_name(name: str, pages: List[PreprocessedPage], ocr_result: OCRResult, engine: OCREngine) -> bool:
    if account_name_in_text(ocr_result.full_text, name):
        return True
    reread = getattr(engine, "reread_images", None)
    if reread is None:
        return False
    return any(
        account_name_in_text(text, name) for text in reread(pages[:_REREAD_PAGES], ocr_result.orientation_angle)
    )


def analyze_document_bytes(
    raw_bytes: bytes,
    is_pdf: bool,
    slot: str,
    max_pages: int = 10,
    ocr_engine: Optional[OCREngine] = None,
    classifier: Optional[HybridDocumentClassifier] = None,
    account_name: Optional[str] = None,
) -> DocumentAnalysisResult:
    """
    Tek bir belge için uçtan uca gerçek backend işleme hattı:
      1. Dosya alındı
      2. Görsel kalitesi kontrol edildi
      3. Belge türü belirlendi
      4. Belge üzerindeki bilgiler okundu
    """
    steps: List[Dict[str, str]] = [
        {"step": 1, "label": "Dosya yükleniyor.", "status": "completed"},
    ]

    # 2. Ön işleme ve görüntü kalitesi kontrolü
    pages: List[PreprocessedPage] = load_and_preprocess_document(
        raw_bytes=raw_bytes,
        is_pdf=is_pdf,
        max_pages=max_pages,
    )
    primary = pages[0]
    quality_score = primary.quality.quality_score
    quality_issues = list(primary.quality.issues)
    steps.append(
        {
            "step": 2,
            "label": "Görsel kalitesi kontrol ediliyor.",
            "status": "completed" if primary.quality.is_readable else "warning",
        }
    )

    # 3. Yerel OCR
    engine = ocr_engine or get_default_ocr_engine()
    ocr_result = engine.recognize_pages(pages)

    # 4. Belge sınıflandırma
    clf = classifier or HybridDocumentClassifier()
    classification = clf.classify(pages=pages, ocr_result=ocr_result, is_pdf=is_pdf)
    steps.append(
        {
            "step": 3,
            "label": "Belge türü belirleniyor.",
            "status": "completed" if classification.predicted_class != "UNKNOWN" else "warning",
        }
    )

    # 5. Belge alanlarını çıkarma (yalnızca okunabilir desteklenen belgelerde)
    expected_class = SLOT_EXPECTED_CLASS.get(slot, "")
    extracted = extract_fields_for_class(classification.predicted_class, ocr_result)
    if account_name and classification.predicted_class == "DISABILITY_REPORT":
        # Raporun metni saklanmaz; yalnızca hesaptaki adın içinde geçip geçmediği tutulur
        extracted["account_name_in_text"] = _find_account_name(account_name, pages, ocr_result, engine)
    steps.append(
        {
            "step": 4,
            "label": "Belge üzerindeki bilgiler okunuyor.",
            "status": "completed" if classification.predicted_class != "UNREADABLE" else "warning",
        }
    )

    # Durum ve kullanıcı mesajı seçimi
    slot_match = classification.predicted_class == expected_class
    if classification.predicted_class == "UNREADABLE":
        processing_status = "unreadable"
        user_message = USER_MESSAGES["UNREADABLE"]
    elif classification.predicted_class == "UNKNOWN":
        processing_status = "low_confidence"
        user_message = USER_MESSAGES["AMBIGUOUS_CLASSIFICATION"]
    elif not slot_match:
        processing_status = "wrong_document"
        user_message = USER_MESSAGES["WRONG_DOCUMENT"]
    elif classification.confidence_tier == "low":
        processing_status = "low_confidence"
        user_message = USER_MESSAGES["AMBIGUOUS_CLASSIFICATION"]
    else:
        processing_status = "processed"
        user_message = "Belge başarıyla okundu ve sınıflandırıldı."

    summary = build_non_pii_extraction_summary(extracted)
    summary["slot_match"] = slot_match
    summary["expected_class"] = expected_class
    summary["quality_issues"] = quality_issues
    summary["classification_reasons"] = classification.reasons
    summary["perspective_corrected"] = primary.visual.perspective_corrected
    summary["deskew_angle"] = primary.visual.deskew_angle
    summary["orientation_angle"] = ocr_result.orientation_angle
    summary["used_embedded_text"] = ocr_result.used_embedded_text

    return DocumentAnalysisResult(
        slot=slot,
        expected_class=expected_class,
        classification=classification,
        ocr=ocr_result,
        quality_score=quality_score,
        quality_issues=quality_issues,
        extracted_fields=extracted,
        non_pii_summary=summary,
        processing_status=processing_status,
        user_message=user_message,
        steps=steps,
    )


def analyze_validated_upload(
    validated: ValidatedUpload,
    slot: str,
    max_pages: int = 10,
    ocr_engine: Optional[OCREngine] = None,
    classifier: Optional[HybridDocumentClassifier] = None,
    account_name: Optional[str] = None,
) -> DocumentAnalysisResult:
    return analyze_document_bytes(
        raw_bytes=validated.raw_bytes,
        is_pdf=validated.is_pdf,
        slot=slot,
        max_pages=max_pages,
        ocr_engine=ocr_engine,
        classifier=classifier,
        account_name=account_name,
    )
