import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

from app.services.documents.classifier import normalize_for_matching
from app.services.documents.ocr_engine import OCRResult

MIN_FIELD_OCR_CONFIDENCE = 0.35


@dataclass
class ExtractedField:
    value: Optional[str]
    confidence: float = 0.0
    valid_format: Optional[bool] = None
    note: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return {
            "value": self.value,
            "confidence": round(float(self.confidence or 0.0), 4),
            "valid_format": self.valid_format,
            "note": self.note,
        }


def validate_tc_kimlik_no(tc_raw: Optional[str]) -> Tuple[bool, str]:
    """
    T.C. kimlik numarasının biçimsel ve algoritmik uygunluğunu denetler:
    - 11 haneli olmalı,
    - İlk hanesi 0 olmamalı,
    - 10. ve 11. hane kontrol kurallarını sağlamalı.

    ÖNEMLİ: Bu kontrol yalnızca biçimsel geçerliliği ölçer; numaranın devlet
    kayıtlarında bulunduğunu veya belgenin gerçek olduğunu kanıtlamaz.
    """
    if not tc_raw:
        return False, "empty"
    digits = re.sub(r"\s+", "", str(tc_raw))
    if not re.fullmatch(r"\d{11}", digits):
        return False, "must_be_11_digits"
    if digits[0] == "0":
        return False, "leading_zero"

    nums = [int(ch) for ch in digits]
    odd_sum = nums[0] + nums[2] + nums[4] + nums[6] + nums[8]
    even_sum = nums[1] + nums[3] + nums[5] + nums[7]
    digit_10 = ((odd_sum * 7) - even_sum) % 10
    if digit_10 != nums[9]:
        return False, "checksum_10_failed"
    digit_11 = sum(nums[:10]) % 10
    if digit_11 != nums[10]:
        return False, "checksum_11_failed"
    return True, "format_and_checksum_valid"


def _compute_field_confidence(value: Optional[str], ocr_result: OCRResult) -> float:
    """Çıkarılan alanın OCR kelime güven skorlarından gerçek alan güvenini hesaplar."""
    if not value:
        return 0.0
    if ocr_result.used_embedded_text:
        return 0.98
    if not ocr_result.words:
        return float(ocr_result.avg_confidence or 0.0)

    val_tokens = [
        normalize_for_matching(tok)
        for tok in re.split(r"[\s./\-:]+", str(value))
        if tok.strip()
    ]
    if not val_tokens:
        return float(ocr_result.avg_confidence or 0.0)

    matched_confs: List[float] = []
    for tok in val_tokens:
        best = None
        for word in ocr_result.words:
            w_norm = normalize_for_matching(word.text)
            if not w_norm:
                continue
            if tok == w_norm or (len(tok) >= 3 and (tok in w_norm or w_norm in tok)):
                if best is None or word.confidence > best:
                    best = word.confidence
        if best is not None:
            matched_confs.append(best)

    if matched_confs:
        return round(sum(matched_confs) / len(matched_confs), 4)
    return round(float(ocr_result.avg_confidence or 0.0) * 0.85, 4)


def _normalize_date(raw: Optional[str]) -> Tuple[Optional[str], bool]:
    """DD.MM.YYYY / DD/MM/YYYY / DD-MM-YYYY / YYYY-MM-DD tarihlerini doğrular ve DD.MM.YYYY formatlar."""
    if not raw:
        return None, False
    cleaned = raw.strip()
    m_dmy = re.search(r"\b(\d{2})[./\-](\d{2})[./\-](\d{4})\b", cleaned)
    if m_dmy:
        d, mo, y = int(m_dmy.group(1)), int(m_dmy.group(2)), int(m_dmy.group(3))
        try:
            dt = datetime(y, mo, d)
            if 1900 <= dt.year <= 2100:
                return dt.strftime("%d.%m.%Y"), True
        except ValueError:
            return f"{d:02d}.{mo:02d}.{y:04d}", False

    m_ymd = re.search(r"\b(\d{4})[./\-](\d{2})[./\-](\d{2})\b", cleaned)
    if m_ymd:
        y, mo, d = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        try:
            dt = datetime(y, mo, d)
            if 1900 <= dt.year <= 2100:
                return dt.strftime("%d.%m.%Y"), True
        except ValueError:
            return f"{d:02d}.{mo:02d}.{y:04d}", False

    return None, False


# Tablolu raporlarda ad ile aynı satırda duran diğer başlıklar; ad bu noktada biter
_NEXT_LABEL_RE = re.compile(
    r"\b(?:baba|anne|ana)\s+adi\b|\bsoyadi\b|\bdogum\b|\bcinsiyet|\bt\s*\.?\s*c\b|\bkimlik\b|\buyru|\byasi?\b|\brapor\b"
    r"|\btarih|\btelefon|\badres|\bprotokol|\bdosya\b|\bveli\b|\bvasi\b|\bbasvuru"
)


def _clean_name_value(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    raw = re.sub(r"\s+", " ", raw).strip()
    next_label = _NEXT_LABEL_RE.search(normalize_for_matching(raw))
    if next_label:
        raw = raw[:next_label.start()]
    # Satır sonundaki etiket kalıntılarını ve gereksiz sembolleri temizle
    text = re.sub(r"[^A-Za-zÇĞİÖŞÜçğıöşü\s\-]", " ", raw)
    text = re.sub(r"\s+", " ", text).strip()
    # Aşırı kısa veya etiket kelimesinden ibaret değerleri ele
    folded = normalize_for_matching(text)
    stop_labels = {
        "adi",
        "soyadi",
        "adi soyadi",
        "ad soyad",
        "given name",
        "adi given name",
        "soyadi surname",
        "surname",
        "dogum tarihi",
        "date of birth",
        "dogum tarihi date of birth",
        "uyrugu",
        "cinsiyeti",
        "seri no",
        "kimlik no",
        "rapor",
        "tarihi",
        "numarasi",
    }
    if not text or len(text) < 2 or folded in stop_labels:
        return None
    if any(tok in folded for tok in ("given name", "surname", "date of birth", "kimlik no")):
        return None
    return text.upper()


def _extract_labeled_value(lines: List[str], label_patterns: List[str], next_line_allowed: bool = True) -> Optional[str]:
    """
    'Etiket: Değer' (aynı satır) veya 'Etiket\nDeğer' (sonraki satır) biçimindeki alanları çıkarır.
    """
    for idx, raw_line in enumerate(lines):
        # normalize_for_matching boşlukları birleştirir; eşleşme konumları aynı kalsın diye satırı da birleştir
        line = re.sub(r"\s+", " ", raw_line).strip()
        folded = normalize_for_matching(line)
        for pat in label_patterns:
            match = re.search(pat, folded)
            if not match:
                continue
            # Aynı satırda etiketten sonra değer var mı?
            after_raw = line[match.end():].strip(" :\t|-")
            # Eğer aynı satırda slash sonrası İngilizce alt etiket varsa (örn. "Soyadı / Surname") atla
            if after_raw.startswith("/") and len(after_raw.split()) <= 3:
                after_raw = ""
            elif "/" in after_raw and any(
                eng in normalize_for_matching(after_raw.split("/", 1)[0])
                for eng in ("surname", "given name", "date of birth", "mother", "father", "identity", "name")
            ):
                parts = after_raw.split(":", 1)
                after_raw = parts[1].strip() if len(parts) > 1 else ""

            # Eğer İngilizce alt etiket kalmışsa temizle
            after_clean = re.sub(
                r"^(?:/\s*)?(?:surname|given\s+name\(?s?\)?|date\s+of\s+birth|tr\s+identity\s+no|mother'?s\s+name|father'?s\s+name|issued\s+by)\s*[:\-]?\s*",
                "",
                after_raw,
                flags=re.IGNORECASE,
            ).strip()

            if after_clean and len(after_clean) >= 2:
                return after_clean

            if next_line_allowed and idx + 1 < len(lines):
                candidate = lines[idx + 1].strip()
                if candidate and len(candidate) >= 2:
                    return candidate
    return None


def _extract_tc_candidates(text: str) -> List[str]:
    """Metindeki 11 haneli T.C. adaylarını (arada boşluk olsa bile) toplar."""
    candidates: List[str] = []
    # 1) Bitişik 11 hane
    for m in re.finditer(r"(?<!\d)([1-9]\d{10})(?!\d)", text or ""):
        candidates.append(m.group(1))
    # 2) Boşluklu veya tireli 11 hane (örn. 123 456 789 01)
    for m in re.finditer(r"(?<!\d)([1-9](?:[\s\-]?\d){10})(?!\d)", text or ""):
        digits = re.sub(r"\D", "", m.group(1))
        if len(digits) == 11 and digits not in candidates:
            candidates.append(digits)
    return candidates


def _select_best_tc(text: str, ocr_result: OCRResult) -> ExtractedField:
    candidates = _extract_tc_candidates(text)
    if not candidates:
        return ExtractedField(value=None, confidence=0.0, valid_format=False, note="not_found")

    # Önce algoritmik kontrolü geçen adayı seç; hiçbiri geçmezse ilk adayı valid_format=False ile döndür
    for cand in candidates:
        is_valid, reason = validate_tc_kimlik_no(cand)
        if is_valid:
            conf = _compute_field_confidence(cand, ocr_result)
            if conf < MIN_FIELD_OCR_CONFIDENCE:
                return ExtractedField(value=None, confidence=conf, valid_format=False, note="low_ocr_confidence")
            return ExtractedField(value=cand, confidence=conf, valid_format=True, note=reason)

    first = candidates[0]
    _, reason = validate_tc_kimlik_no(first)
    conf = _compute_field_confidence(first, ocr_result)
    if conf < MIN_FIELD_OCR_CONFIDENCE:
        return ExtractedField(value=None, confidence=conf, valid_format=False, note="low_ocr_confidence")
    return ExtractedField(value=first, confidence=conf, valid_format=False, note=reason)


def extract_disability_report(ocr_result: OCRResult) -> Dict[str, Any]:
    """
    Engelli sağlık kurulu raporundan belgede gerçekten bulunan alanları çıkarır:
    - T.C. kimlik numarası
    - Ad ve soyad
    - Doğum tarihi (varsa)
    - Rapor tarihi
    - Rapor numarası
    - Engel oranı (varsa)
    - Rapor geçerlilik süresi (varsa)

    Belgede bulunmayan hiçbir alanı üretmez veya tahmin etmez.
    """
    # PDF metninde "Ş", "İ" gibi harfler iki parçaya ayrılmış olabilir; birleştirilmezse ad bölünür
    text = unicodedata.normalize("NFC", ocr_result.full_text or "")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    tc_field = _select_best_tc(text, ocr_result)

    # Ad ve Soyad
    raw_full = _extract_labeled_value(
        lines,
        [r"\badi\s+soyadi\b", r"\bad\s+soyad\b", r"\bhasta\s+adi\s+soyadi\b", r"\bbasvuran\s+adi\b"],
    )
    full_val = _clean_name_value(raw_full)
    first_val: Optional[str] = None
    surname_val: Optional[str] = None

    if full_val and len(full_val.split()) >= 2:
        parts = full_val.split()
        first_val = " ".join(parts[:-1])
        surname_val = parts[-1]
    else:
        raw_first = _extract_labeled_value(lines, [r"(?<!soy)(?<!baba )(?<!anne )(?<!ana )(?<!hastane )\badi\b(?!\s*soyadi)"])
        raw_sur = _extract_labeled_value(lines, [r"\bsoyadi\b"])
        first_val = _clean_name_value(raw_first)
        surname_val = _clean_name_value(raw_sur)
        if first_val and surname_val:
            full_val = f"{first_val} {surname_val}"

    full_conf = _compute_field_confidence(full_val, ocr_result)
    if full_val and full_conf < MIN_FIELD_OCR_CONFIDENCE:
        full_val, first_val, surname_val = None, None, None

    # Doğum tarihi (raporda varsa)
    raw_birth = _extract_labeled_value(lines, [r"\bdogum\s+tarihi\b"])
    birth_val, birth_valid = _normalize_date(raw_birth)
    birth_conf = _compute_field_confidence(birth_val, ocr_result)
    if birth_val and birth_conf < MIN_FIELD_OCR_CONFIDENCE:
        birth_val, birth_valid = None, False

    # Rapor tarihi
    raw_rdate = _extract_labeled_value(lines, [r"\brapor\s+tarihi\b", r"\bduzenleme\s+tarihi\b"])
    rdate_val, rdate_valid = _normalize_date(raw_rdate)
    rdate_conf = _compute_field_confidence(rdate_val, ocr_result)
    if rdate_val and rdate_conf < MIN_FIELD_OCR_CONFIDENCE:
        rdate_val, rdate_valid = None, False

    # Rapor numarası
    raw_rno = _extract_labeled_value(
        lines, [r"\brapor\s+numarasi\b", r"\brapor\s+no\b", r"\be-?rapor\s+no\b"]
    )
    rno_val: Optional[str] = None
    if raw_rno:
        m_rno = re.search(r"[A-Za-z0-9\-/]{4,36}", raw_rno)
        if m_rno:
            rno_val = m_rno.group(0)
    rno_conf = _compute_field_confidence(rno_val, ocr_result)
    if rno_val and rno_conf < MIN_FIELD_OCR_CONFIDENCE:
        rno_val = None

    # Engel oranı (varsa, %1 - %100)
    rate_val: Optional[str] = None
    rate_raw = _extract_labeled_value(
        lines, [r"\bengel\s+orani\b", r"\bengellilik\s+orani\b", r"\bfonksiyon\s+kayb[iı]\b"]
    )
    for src in (rate_raw or "", text):
        if not src:
            continue
        m_rate = re.search(r"(?:%\s*(\d{1,3})|(\d{1,3})\s*%)", src)
        if m_rate:
            num = int(m_rate.group(1) or m_rate.group(2))
            if 1 <= num <= 100:
                rate_val = f"%{num}"
                break
        elif src == rate_raw:
            m_plain = re.search(r"\b(\d{1,3})\b", src)
            if m_plain:
                num = int(m_plain.group(1))
                if 1 <= num <= 100:
                    rate_val = f"%{num}"
                    break
    rate_conf = _compute_field_confidence(rate_val, ocr_result)
    if rate_val and rate_conf < MIN_FIELD_OCR_CONFIDENCE:
        rate_val = None

    # Geçerlilik süresi (varsa)
    raw_validity = _extract_labeled_value(
        lines, [r"\bgecerlilik\s+suresi\b", r"\brapor\s+suresi\b", r"\bsureklilik\b"]
    )
    validity_val: Optional[str] = None
    if raw_validity:
        validity_val = raw_validity[:80].strip()
    else:
        folded = normalize_for_matching(text)
        if "surekli" in folded:
            validity_val = "Sürekli"
        else:
            m_yr = re.search(r"\b(\d{1,2})\s*(?:yil|yıl|ay)\b", folded)
            if m_yr:
                validity_val = m_yr.group(0)
    validity_conf = _compute_field_confidence(validity_val, ocr_result)
    if validity_val and validity_conf < MIN_FIELD_OCR_CONFIDENCE:
        validity_val = None

    return {
        "document_type": "DISABILITY_REPORT",
        "is_official_verification": False,
        "official_verification_status": "manual_review_required",
        "official_verification_note": (
            "Engelli sağlık kurulu raporunun resmî doğrulaması yalnızca yetkili sistemler üzerinden "
            "manuel olarak yapılabilir. Bu çıktı yalnızca OCR bilgi çıkarmasıdır."
        ),
        "fields": {
            "tc_no": tc_field.to_dict(),
            "first_name": ExtractedField(
                value=first_val,
                confidence=_compute_field_confidence(first_val, ocr_result),
                valid_format=bool(first_val),
                note="extracted" if first_val else "not_found",
            ).to_dict(),
            "surname": ExtractedField(
                value=surname_val,
                confidence=_compute_field_confidence(surname_val, ocr_result),
                valid_format=bool(surname_val),
                note="extracted" if surname_val else "not_found",
            ).to_dict(),
            "full_name": ExtractedField(
                value=full_val,
                confidence=full_conf,
                valid_format=bool(full_val),
                note="extracted" if full_val else "not_found",
            ).to_dict(),
            "birth_date": ExtractedField(
                value=birth_val,
                confidence=birth_conf,
                valid_format=birth_valid if birth_val else False,
                note="extracted" if birth_val else "not_found",
            ).to_dict(),
            "report_date": ExtractedField(
                value=rdate_val,
                confidence=rdate_conf,
                valid_format=rdate_valid if rdate_val else False,
                note="extracted" if rdate_val else "not_found",
            ).to_dict(),
            "report_number": ExtractedField(
                value=rno_val,
                confidence=rno_conf,
                valid_format=bool(rno_val),
                note="extracted" if rno_val else "not_found",
            ).to_dict(),
            "disability_rate": ExtractedField(
                value=rate_val,
                confidence=rate_conf,
                valid_format=bool(rate_val),
                note="extracted" if rate_val else "not_found",
            ).to_dict(),
            "validity_period": ExtractedField(
                value=validity_val,
                confidence=validity_conf,
                valid_format=bool(validity_val),
                note="extracted" if validity_val else "not_found",
            ).to_dict(),
        },
    }


def extract_fields_for_class(predicted_class: str, ocr_result: OCRResult) -> Dict[str, Any]:
    """Yalnızca sağlık raporundan bilgi okur; kimlik ve diğer belgelerden hiçbir alan çıkarılmaz."""
    if predicted_class == "DISABILITY_REPORT":
        return extract_disability_report(ocr_result)
    return {
        "document_type": predicted_class,
        "is_official_verification": False,
        "fields": {},
    }


def build_non_pii_extraction_summary(extracted: Dict[str, Any]) -> Dict[str, Any]:
    """
    Kişisel veri (T.C., isim, rapor no vb.) sızdırmadan yalnızca hangi alanların
    bulunduğunu ve biçimsel geçerlilik/güven skorlarını özetler.
    """
    fields = extracted.get("fields") or {}
    summary: Dict[str, Any] = {
        "document_type": extracted.get("document_type"),
        "is_official_verification": False,
        "fields_status": {},
    }
    for key, info in fields.items():
        if not isinstance(info, dict):
            continue
        summary["fields_status"][key] = {
            "present": bool(info.get("value")),
            "valid_format": info.get("valid_format"),
            "confidence": round(float(info.get("confidence") or 0.0), 4),
        }
    return summary
