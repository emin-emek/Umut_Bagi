import re
import unicodedata
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple

from app.services.documents.classifier import normalize_for_matching

# Şartname Bölüm 8 — Standart kullanıcı mesajları
USER_MESSAGES = {
    "MATCH": "Rapordaki bilgiler hesabınızla tutarlı görünüyor. Başvurunuz yönetici incelemesine alındı.",
    "WRONG_DOCUMENT": "Bu dosya engelli sağlık kurulu raporu gibi görünmüyor. Lütfen raporunuzu yükleyin.",
    "IDENTITY_DOCUMENT": (
        "Bu dosya bir kimlik belgesi gibi görünüyor. Kimlik görüntüsü almıyoruz, dosya kaydedilmedi. "
        "Lütfen engelli sağlık kurulu raporunuzu yükleyin."
    ),
    "UNREADABLE": "Belgenizdeki bazı bilgiler okunamadı. Lütfen daha net bir görsel yükleyin.",
    "MISMATCH": "Rapordaki adı hesabınızdaki adla eşleştiremedik. Okuma hatası olabilir; raporunuzu yönetici kendisi kontrol edecek.",
    "NAME_FOUND": "Adınız raporda bulundu. Başvurunuz yönetici incelemesine alındı.",
    "AMBIGUOUS_CLASSIFICATION": "Yüklediğiniz belge türü belirlenemedi. Lütfen belgenizi yeniden yükleyin.",
    "MANUAL_REVIEW": "Raporunuz ek kontrol gerektiriyor. Başvurunuzu yönetici inceleyecek.",
    "INCOMPLETE": "Rapordaki ad veya T.C. kimlik numarası okunamadı. Lütfen daha net bir görsel yükleyin.",
    "DUPLICATE_FILE": "Bu dosya bu başvuruya zaten yüklenmiş.",
}


@dataclass
class ConsistencyResult:
    status: str  # MATCH, MISMATCH, INCOMPLETE, UNREADABLE, MANUAL_REVIEW
    user_message: str
    field_comparisons: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    reasons: List[str] = field(default_factory=list)
    requires_manual_review: bool = True

    def to_safe_summary(self) -> Dict[str, Any]:
        """PII içermeyen karşılaştırma özeti döndürür."""
        return {
            "status": self.status,
            "field_comparisons": self.field_comparisons,
            "reasons": self.reasons,
            "requires_manual_review": self.requires_manual_review,
            "is_official_verification": False,
        }


def levenshtein_distance(a: str, b: str) -> int:
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    prev = list(range(len(b) + 1))
    for i, ch_a in enumerate(a, start=1):
        curr = [i]
        for j, ch_b in enumerate(b, start=1):
            cost = 0 if ch_a == ch_b else 1
            curr.append(min(curr[j - 1] + 1, prev[j] + 1, prev[j - 1] + cost))
        prev = curr
    return prev[-1]


def normalized_similarity(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    max_len = max(len(a), len(b))
    if max_len == 0:
        return 1.0
    return round(1.0 - (levenshtein_distance(a, b) / max_len), 4)


def _norm_name(value: Optional[str]) -> str:
    if not value:
        return ""
    folded = normalize_for_matching(unicodedata.normalize("NFC", value))
    folded = re.sub(r"[^a-z\s]", " ", folded)
    return re.sub(r"\s+", " ", folded).strip()


def _field_val(extracted: Optional[Dict[str, Any]], key: str) -> Optional[str]:
    if not extracted:
        return None
    fields = extracted.get("fields") or {}
    entry = fields.get(key)
    if isinstance(entry, dict):
        return entry.get("value")
    return None


def _field_valid(extracted: Optional[Dict[str, Any]], key: str) -> Optional[bool]:
    if not extracted:
        return None
    fields = extracted.get("fields") or {}
    entry = fields.get(key)
    if isinstance(entry, dict):
        return entry.get("valid_format")
    return None


# Tablolu raporlarda ad ile soyad farklı sütunlardan ayrı satırlara düşebilir; bu kadar kelime içinde aranır
_NAME_WINDOW = 12


def account_name_in_text(text: Optional[str], account_name: Optional[str]) -> bool:
    """
    Hesaptaki ad soyadın raporda geçip geçmediğine bakar. PDF'lerde metin görünenden farklı sırada gelebildiği
    için etiketin yanından okunan ad yanlış çıkabilir. Soyadı önce, harfleri aralıklı veya bitişik yazılmış
    adlar da bulunur. Sonuç yalnızca yöneticiye yardımcı olur, başvuruyu onaylamaz.
    """
    name = _norm_name(account_name).split()
    words = _norm_name(text).split()
    if len(name) < 2:
        return False

    compact = "".join(words)
    if any("".join(order) in compact for order in (name, name[-1:] + name[:-1])):
        return True

    def same(a: str, b: str) -> bool:
        return a == b or (min(len(a), len(b)) >= 4 and levenshtein_distance(a, b) == 1)

    positions = [[i for i, word in enumerate(words) if same(part, word)] for part in name]
    return any(
        all(any(abs(i - start) < _NAME_WINDOW for i in found) for found in positions[1:]) for start in positions[0]
    )


def _compare_name_field(val1: Optional[str], val2: Optional[str]) -> Tuple[str, Dict[str, Any]]:
    n1 = _norm_name(val1)
    n2 = _norm_name(val2)
    if not n1 or not n2:
        return "missing", {"status": "missing", "similarity": None, "edit_distance": None}

    dist = levenshtein_distance(n1, n2)
    sim = normalized_similarity(n1, n2)

    if sorted(n1.split()) == sorted(n2.split()):
        return "match", {"status": "match", "similarity": 1.0, "edit_distance": 0}
    # Tek karakter OCR hatası (veya 2 karakter uzun isimlerde yüksek benzerlik) -> otomatik ret yok
    if dist == 1 or (len(n1) >= 6 and len(n2) >= 6 and dist <= 2 and sim >= 0.85):
        return "near_match_ocr_tolerance", {
            "status": "near_match_ocr_tolerance",
            "similarity": sim,
            "edit_distance": dist,
        }
    # İkinci ad yalnızca birinde yazıyor olabilir (Ayşe Demir / Ayşe Nur Demir)
    shorter, longer = sorted((set(n1.split()), set(n2.split())), key=len)
    if len(shorter) >= 2 and shorter <= longer:
        return "partial_match", {"status": "partial_match", "similarity": sim, "edit_distance": dist}
    return "mismatch", {"status": "mismatch", "similarity": sim, "edit_distance": dist}


def check_report_against_account(
    report_doc: Optional[Dict[str, Any]], account_name: Optional[str]
) -> ConsistencyResult:
    """
    Yüklenen raporu hesap sahibinin adıyla karşılaştırır ve T.C. kimlik numarasının biçimini denetler.

    `report_doc`: {"predicted_class": str, "confidence_tier": "high"|"medium"|"low", "extracted": dict}

    Bu yalnızca yöneticiye yardımcı bir ön kontroldür; raporun gerçek olduğunu göstermez ve hiçbir
    başvuruyu otomatik olarak onaylamaz veya reddetmez.
    """
    comparisons: Dict[str, Dict[str, Any]] = {}

    def result(status: str, message_key: str, reason: str) -> ConsistencyResult:
        return ConsistencyResult(
            status=status,
            user_message=USER_MESSAGES[message_key],
            field_comparisons=comparisons,
            reasons=[reason],
        )

    if not report_doc:
        return result("INCOMPLETE", "INCOMPLETE", "missing_required_documents")

    predicted = report_doc.get("predicted_class")
    if predicted == "UNREADABLE":
        return result("UNREADABLE", "UNREADABLE", "disability_report_unreadable")
    if predicted == "UNKNOWN":
        return result("MANUAL_REVIEW", "AMBIGUOUS_CLASSIFICATION", "disability_report_unknown_class")
    if predicted != "DISABILITY_REPORT":
        return result("MANUAL_REVIEW", "WRONG_DOCUMENT", f"disability_report_wrong_document:{predicted}")

    extracted = report_doc.get("extracted") or {}
    tc_present = bool(_field_val(extracted, "tc_no"))
    tc_valid = _field_valid(extracted, "tc_no")
    comparisons["tc_no"] = {"status": "present" if tc_present else "missing", "report_format_valid": tc_valid}

    report_name = _field_val(extracted, "full_name") or " ".join(
        filter(None, (_field_val(extracted, "first_name"), _field_val(extracted, "surname")))
    )
    name_status, comparisons["full_name"] = _compare_name_field(account_name, report_name)

    if name_status in ("missing", "mismatch") and extracted.get("account_name_in_text"):
        name_status = comparisons["full_name"]["status"] = "found_elsewhere"

    if not tc_present:
        return result("INCOMPLETE", "INCOMPLETE", "tc_no_missing")
    if name_status == "missing":
        return result("INCOMPLETE", "INCOMPLETE", "name_missing_in_document")
    if name_status == "mismatch":
        return result("MISMATCH", "MISMATCH", "name_mismatch")
    if tc_valid is False:
        return result("MANUAL_REVIEW", "MANUAL_REVIEW", "tc_checksum_invalid")
    if name_status in ("found_elsewhere", "partial_match"):
        return result("MANUAL_REVIEW", "NAME_FOUND", f"name_{name_status}")
    if name_status == "near_match_ocr_tolerance":
        return result("MANUAL_REVIEW", "MANUAL_REVIEW", "name_single_char_ocr_tolerance")
    if report_doc.get("confidence_tier", "low") == "low":
        return result("MANUAL_REVIEW", "AMBIGUOUS_CLASSIFICATION", "low_classification_confidence")
    return result("MATCH", "MATCH", "report_matches_account")
