"""
Sesle ilan açarken sırayla sorulan soruların cevaplarını ayıklar. Seçenekli sorular (akülü mü, manuel mi) tarayıcıda
anlaşılır; buraya eşya adı, il ve ilçe, telefon, adres ve açıklama gelir. Cevap kaydedilmez.
"""
import re
from types import SimpleNamespace

from app.services import device_specs
from app.services.matching import detect_device, known_values
from app.services.message_filter import has_private_info
from app.services.photo_assistant import CATEGORIES
from app.services.voice_assistant import (
    _extract_location,
    analyze_voice_transcript,
    normalize_category,
    parse_registration_answer,
    tr_capitalize,
    tr_lower,
)

# Kayıtla aynı biçimde ayıklanan alanlar
SHARED_FIELDS = ("phone", "place", "street")
MAX_ITEM_LENGTH = 80

_ITEM_FILLERS = re.compile(
    r"\b(?:merhaba|selam|şey|ee+|ıı+|ben|biz|benim|bizim|elimde|elimizde|evde|bende|bir\s+tane|bir\s+adet|bir|var|"
    r"bağışlamak|bağışlıyorum|bağışlayacağım|bağış|vermek|veriyorum|vereceğim|istiyorum|istiyoruz|isterim|"
    r"ihtiyacım|ihtiyacımız|ihtiyaç|lazım|gerekiyor|gerek|arıyorum|arıyoruz|acil|lütfen|onu|bunu)\b"
)


def _first_upper(text):
    return tr_capitalize(text[:1]) + text[1:] if text else text


def _item_name(text):
    """Tanınmayan eşyanın adını cümleden ayırır: 'elimde bir satranç takımı var' -> 'Satranç takımı'."""
    name = re.sub(r"\s+", " ", _ITEM_FILLERS.sub(" ", tr_lower(text))).strip(" .,;:!?")
    return _first_upper(name[:MAX_ITEM_LENGTH].strip())


def _known_specs(device, text, is_need):
    """Cümlede zaten söylenen özellikler yeniden sorulmaz."""
    specs = {}
    for key, value in known_values(SimpleNamespace(title=text, description=""), device).items():
        if isinstance(value, set):
            value = next(iter(value)) if len(value) == 1 else None
        if value is not None:
            specs[key] = value
    return device_specs.parse_specs(device.key, specs, is_need)[0]


def parse_item(text, listing_type, **evren):
    """Söylenen eşyayı döndürür. Yerel kurallar tanımazsa EVREN'e (anahtar varsa) maskelenmiş cümle sorulur."""
    is_need = listing_type == "need"
    if has_private_info(text):
        return None, "Güvenliğiniz için telefon veya adres söylemeyin. Yalnızca eşyanın adını söyleyin."
    device = detect_device(text)
    category = None
    name = _item_name(text)
    if device is None and evren.get("api_key"):
        result = analyze_voice_transcript(transcript=text, listing_type=listing_type, **evren)
        found = result["draft"].get("device_name") if result["engine"] == "evren" else None
        if isinstance(found, str) and found.strip() and not has_private_info(found):
            device = detect_device(found)
            name = _first_upper(found.strip()[:MAX_ITEM_LENGTH])
            category = normalize_category(result["draft"].get("category"))
    if device is None and len(name) < 3:
        return None, "Eşyanın adını anlayamadım. Örneğin tekerlekli sandalye deyin."
    specs = _known_specs(device, text, is_need) if device else {}
    city, district = _extract_location(text)
    title = _first_upper(device.label) if device else name
    return {
        "device": device.key if device else device_specs.OTHER_DEVICE,
        "title": title,
        "category": CATEGORIES.get(device.key, "Medikal") if device else (category or "Diğer"),
        "specs": specs,
        "summary": ", ".join([title, *device_specs.describe(device.key, specs, is_need)]) if device else title,
        "place": f"{district}/{city}" if city and district else None,
    }, None


def parse_note(text):
    note = re.sub(r"\s+", " ", text).strip()
    if has_private_info(note):
        return None, "Bu metin ilanda görünür. Güvenliğiniz için telefon, adres veya kimlik numarası söylemeyin."
    return (_first_upper(note), None) if len(note) >= 3 else (None, "Anlayamadım. Tekrar söyler misiniz?")


def parse_listing_answer(field, transcript, listing_type, **evren):
    """(değer, anlaşılmadıysa söylenecek cümle) döndürür; bilinmeyen alanda ValueError verir."""
    if field == "item":
        return parse_item(transcript, listing_type, **evren)
    if field == "typed_item":  # Formda elle yazılan eşya; yapay zekâya gönderilmez
        device = detect_device(transcript)
        return (device.key if device else None), None
    if field == "note":
        return parse_note(transcript)
    if field in SHARED_FIELDS:
        return parse_registration_answer(field, transcript)
    raise ValueError(field)
