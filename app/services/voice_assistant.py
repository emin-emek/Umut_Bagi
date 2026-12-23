import http.client
import json
import re
import ssl
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

from app.services.phone import normalize_mobile

try:
    import certifi
except ImportError:
    certifi = None


def _build_ssl_context() -> ssl.SSLContext:
    """Windows ve Linux ortamlarında EVREN API TLS doğrulaması için certifi CA paketini kullanır."""
    if certifi is not None:
        return ssl.create_default_context(cafile=certifi.where())
    return ssl.create_default_context()

ALLOWED_CATEGORIES = ("Medikal", "Erişilebilirlik", "Eğitim", "Teknoloji", "Diğer")

# Türkiye'nin 81 ili (küçük harf Türkçe normalizasyon anahtarı -> standart yazım)
TURKISH_PROVINCES: Dict[str, str] = {
    "adana": "Adana",
    "adiyaman": "Adıyaman",
    "adıyaman": "Adıyaman",
    "afyonkarahisar": "Afyonkarahisar",
    "afyon": "Afyonkarahisar",
    "agri": "Ağrı",
    "ağrı": "Ağrı",
    "aksaray": "Aksaray",
    "amasya": "Amasya",
    "ankara": "Ankara",
    "antalya": "Antalya",
    "ardahan": "Ardahan",
    "artvin": "Artvin",
    "aydin": "Aydın",
    "aydın": "Aydın",
    "balikesir": "Balıkesir",
    "balıkesir": "Balıkesir",
    "bartin": "Bartın",
    "bartın": "Bartın",
    "batman": "Batman",
    "bayburt": "Bayburt",
    "bilecik": "Bilecik",
    "bingol": "Bingöl",
    "bingöl": "Bingöl",
    "bitlis": "Bitlis",
    "bolu": "Bolu",
    "burdur": "Burdur",
    "bursa": "Bursa",
    "canakkale": "Çanakkale",
    "çanakkale": "Çanakkale",
    "cankiri": "Çankırı",
    "çankırı": "Çankırı",
    "corum": "Çorum",
    "çorum": "Çorum",
    "denizli": "Denizli",
    "diyarbakir": "Diyarbakır",
    "diyarbakır": "Diyarbakır",
    "duzce": "Düzce",
    "düzce": "Düzce",
    "edirne": "Edirne",
    "elazig": "Elazığ",
    "elazığ": "Elazığ",
    "erzincan": "Erzincan",
    "erzurum": "Erzurum",
    "eskisehir": "Eskişehir",
    "eskişehir": "Eskişehir",
    "gaziantep": "Gaziantep",
    "giresun": "Giresun",
    "gumushane": "Gümüşhane",
    "gümüşhane": "Gümüşhane",
    "hakkari": "Hakkari",
    "hatay": "Hatay",
    "igdir": "Iğdır",
    "ığdır": "Iğdır",
    "isparta": "Isparta",
    "ısparta": "Isparta",
    "istanbul": "İstanbul",
    "izmir": "İzmir",
    "kahramanmaras": "Kahramanmaraş",
    "kahramanmaraş": "Kahramanmaraş",
    "karabuk": "Karabük",
    "karabük": "Karabük",
    "karaman": "Karaman",
    "kars": "Kars",
    "kastamonu": "Kastamonu",
    "kayseri": "Kayseri",
    "kilis": "Kilis",
    "kirikkale": "Kırıkkale",
    "kırıkkale": "Kırıkkale",
    "kirklareli": "Kırklareli",
    "kırklareli": "Kırklareli",
    "kirsehir": "Kırşehir",
    "kırşehir": "Kırşehir",
    "kocaeli": "Kocaeli",
    "konya": "Konya",
    "kutahya": "Kütahya",
    "kütahya": "Kütahya",
    "malatya": "Malatya",
    "manisa": "Manisa",
    "mardin": "Mardin",
    "mersin": "Mersin",
    "mugla": "Muğla",
    "muğla": "Muğla",
    "mus": "Muş",
    "muş": "Muş",
    "nevsehir": "Nevşehir",
    "nevşehir": "Nevşehir",
    "nigde": "Niğde",
    "niğde": "Niğde",
    "ordu": "Ordu",
    "osmaniye": "Osmaniye",
    "rize": "Rize",
    "sakarya": "Sakarya",
    "samsun": "Samsun",
    "sanliurfa": "Şanlıurfa",
    "şanlıurfa": "Şanlıurfa",
    "siirt": "Siirt",
    "sinop": "Sinop",
    "sirnak": "Şırnak",
    "şırnak": "Şırnak",
    "sivas": "Sivas",
    "tekirdag": "Tekirdağ",
    "tekirdağ": "Tekirdağ",
    "tokat": "Tokat",
    "trabzon": "Trabzon",
    "tunceli": "Tunceli",
    "usak": "Uşak",
    "uşak": "Uşak",
    "van": "Van",
    "yalova": "Yalova",
    "yozgat": "Yozgat",
    "zonguldak": "Zonguldak",
}

_PHONE_PATTERN = re.compile(r"(?<!\d)(?:\+?90[\s-]?)?(?:0?5\d{2}[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2})(?!\d)")
_TC_PATTERN = re.compile(r"\b[1-9]\d{10}\b")
_EMAIL_PATTERN = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_SPOKEN_EMAIL_PATTERN = re.compile(
    r"\b[A-Za-zÇĞİÖŞÜçğıöşü0-9._\-]+(?:\s+(?:nokta|dot|alt\s*tire|tire)\s+[A-Za-zÇĞİÖŞÜçğıöşü0-9._\-]+)*"
    r"\s+(?:et|at|kuyruklu\s+a)\s+[A-Za-zÇĞİÖŞÜçğıöşü0-9.\-]+\s+(?:nokta|dot)\s+[A-Za-z]{2,}(?:\s+(?:nokta|dot)\s+[A-Za-z]{2,})?\b",
    re.IGNORECASE,
)
_SPOKEN_PHONE_PATTERN = re.compile(
    r"\b(?:sıfır|sifir)\s+(?:beş|bes)\s+(?:yüz|yuz)(?:\s+(?:sıfır|sifir|bir|iki|üç|uc|dört|dort|beş|bes|altı|alti|yedi|sekiz|dokuz|on|yirmi|otuz|kırk|kirk|elli|altmış|altmis|yetmiş|yetmis|seksen|doksan|yüz|yuz)){5,12}\b",
    re.IGNORECASE,
)
_STREET_ADDRESS_PATTERN = re.compile(
    r"\b[A-ZÇĞİÖŞÜa-zçğıöşü0-9]+\s+Mah(?:allesi|\.)\s+[^\n,;.]{3,120}",
    re.IGNORECASE,
)

_SUFFIX_PATTERN = re.compile(
    r"(?:'|\u2019)(?:da|de|ta|te|dan|den|tan|ten|dayım|deyim|tayım|teyim|dıyım|diyim|dım|dim|lı|li|lu|lü|lıyım|liyim|luyum|lüyüm|ya|ye|a|e)$"
    r"|(?:dayım|deyim|tayım|teyim|dıyım|diyim|lıyım|liyim|luyum|lüyüm|dan|den|tan|ten)$",
    re.IGNORECASE,
)

_NON_DISTRICT_TOKENS = {
    "arıyorum",
    "ariyorum",
    "yazıyorum",
    "yaziyorum",
    "geliyorum",
    "yaşıyorum",
    "yasiyorum",
    "oturuyorum",
    "ikamet",
    "merhaba",
    "selam",
    "ben",
    "biz",
    "için",
    "icin",
    "acil",
    "lazım",
    "lazim",
    "var",
    "yok",
    "bağışlamak",
    "bagislamak",
    "istiyorum",
    "ihtiyacım",
    "ihtiyacim",
    "ihtiyacımız",
    "ihtiyacimiz",
    "elimde",
    "bölgesi",
    "bolgesi",
    "merkez",
    "tekerlekli",
    "akülü",
    "akulu",
    "manuel",
    "katlanabilir",
    "elektrikli",
    "sandalye",
    "işitme",
    "isitme",
    "braille",
    "beyaz",
    "baston",
    "tablet",
    "bilgisayar",
    "hasta",
    "oksijen",
    "kullanılmış",
    "kullanilmis",
    "sıfır",
    "sifir",
    "temiz",
    "bir",
}

_DRAFT_TEXT_FIELDS = (
    "title",
    "category",
    "device_name",
    "sub_type",
    "city",
    "district",
    "condition",
    "physical_notes",
    "description",
    "raw_notes",
)

_EVREN_RESPONSE_SCHEMA: Dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "title": {"type": "STRING"},
        "category": {
            "type": "STRING",
            "enum": list(ALLOWED_CATEGORIES),
        },
        "device_name": {"type": "STRING", "nullable": True},
        "sub_type": {"type": "STRING", "nullable": True},
        "city": {"type": "STRING", "nullable": True},
        "district": {"type": "STRING", "nullable": True},
        "condition": {"type": "STRING", "nullable": True},
        "weight_kg": {"type": "INTEGER", "nullable": True},
        "battery_number": {"type": "STRING", "nullable": True},
        "physical_notes": {"type": "STRING", "nullable": True},
        "urgency_score": {"type": "INTEGER"},
        "description": {"type": "STRING"},
        "missing_fields": {
            "type": "ARRAY",
            "items": {"type": "STRING"},
        },
        "follow_up_question": {"type": "STRING", "nullable": True},
        "confirmation_speech": {"type": "STRING"},
    },
    "required": [
        "title",
        "category",
        "urgency_score",
        "description",
        "missing_fields",
        "confirmation_speech",
    ],
}


def tr_lower(text: str) -> str:
    """Türkçe I/İ dönüşümlerini koruyarak metni küçük harfe çevirir."""
    return (text or "").replace("İ", "i").replace("I", "ı").lower()


def tr_capitalize(word: str) -> str:
    """Türkçe i/ı kuralına uygun şekilde ilk harfi büyütür."""
    cleaned = (word or "").strip()
    if not cleaned:
        return ""
    first = cleaned[0]
    rest = tr_lower(cleaned[1:])
    upper_first = "İ" if first == "i" else ("I" if first == "ı" else first.upper())
    return upper_first + rest


def redact_pii(text: str) -> Tuple[str, bool]:
    """
    KVKK uyumu için konuşma metnini yapay zekâ servisine (EVREN AI) göndermeden önce
    T.C. Kimlik numarası, rakam/sesli telefon numarası, e-posta ve açık sokak/mahalle
    adresi örüntülerini maskeler (İl ve İlçe bilgisini konum eşleştirmesi için korur).
    """
    redacted = False
    cleaned = text or ""

    if _TC_PATTERN.search(cleaned):
        cleaned = _TC_PATTERN.sub("[KIMLIK_GIZLENDI]", cleaned)
        redacted = True

    if _PHONE_PATTERN.search(cleaned):
        cleaned = _PHONE_PATTERN.sub("[TELEFON_GIZLENDI]", cleaned)
        redacted = True

    if _SPOKEN_PHONE_PATTERN.search(cleaned):
        cleaned = _SPOKEN_PHONE_PATTERN.sub("[TELEFON_GIZLENDI]", cleaned)
        redacted = True

    if _EMAIL_PATTERN.search(cleaned):
        cleaned = _EMAIL_PATTERN.sub("[EPOSTA_GIZLENDI]", cleaned)
        redacted = True

    if _SPOKEN_EMAIL_PATTERN.search(cleaned):
        cleaned = _SPOKEN_EMAIL_PATTERN.sub("[EPOSTA_GIZLENDI]", cleaned)
        redacted = True

    if _STREET_ADDRESS_PATTERN.search(cleaned):
        cleaned = _STREET_ADDRESS_PATTERN.sub("[ADRES_GIZLENDI]", cleaned)
        redacted = True

    return cleaned, redacted


def _redact_draft(value: Any) -> Any:
    """İstemciden gelen önceki taslaktaki metinleri de harici servise göndermeden önce maskeler."""
    if isinstance(value, str):
        return redact_pii(value)[0]
    if isinstance(value, dict):
        return {key: _redact_draft(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_redact_draft(item) for item in value]
    return value


def _sanitize_draft(draft: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """İstemcinin gönderdiği taslaktaki hatalı türleri ayıklar."""
    cleaned = dict(draft or {})
    if not isinstance(cleaned.get("specs"), dict):
        cleaned["specs"] = {}
    try:
        cleaned["urgency_score"] = max(1, min(10, int(cleaned.get("urgency_score") or 5)))
    except (TypeError, ValueError, OverflowError):
        cleaned["urgency_score"] = 5
    for key in _DRAFT_TEXT_FIELDS:
        if cleaned.get(key) is not None and not isinstance(cleaned[key], str):
            cleaned[key] = None
    return cleaned


def _locative(place: str) -> str:
    """Yer adına ünlü/ünsüz uyumuna göre bulunma eki ekler (İzmir'de, Ankara'da, Gaziantep'te)."""
    low = tr_lower(place)
    last_vowel = next((ch for ch in reversed(low) if ch in "aeıioöuü"), "a")
    consonant = "t" if low[-1:] in tuple("fstkçşhp") else "d"
    return f"{place}'{consonant}{'e' if last_vowel in 'eiöü' else 'a'}"


def normalize_category(raw_category: Optional[str]) -> str:
    """Kategoriyi platformun desteklediği standart değerlerden birine eşler."""
    low = tr_lower(raw_category or "").strip()
    if "medikal" in low or "sağlık" in low or "saglik" in low or "tıbbi" in low:
        return "Medikal"
    if "eriş" in low or "eris" in low or "ulaş" in low:
        return "Erişilebilirlik"
    if "eğit" in low or "egit" in low or "braille" in low or "kitap" in low:
        return "Eğitim"
    if "teknoloj" in low or "yazılım" in low or "yazilim" in low or "cihaz" in low:
        return "Teknoloji"
    for allowed in ALLOWED_CATEGORIES:
        if tr_lower(allowed) == low:
            return allowed
    return "Diğer"


def _clean_location_token(token: str) -> str:
    stripped = re.sub(r"^[^\wçğıöşüÇĞİÖŞÜ]+|[^\wçğıöşüÇĞİÖŞÜ]+$", "", token or "")
    has_apostrophe = ("'" in stripped) or ("\u2019" in stripped)
    no_apostrophe = stripped.split("'")[0].split("\u2019")[0]
    if tr_lower(no_apostrophe) in TURKISH_PROVINCES:
        return no_apostrophe
    if has_apostrophe:
        return no_apostrophe
    candidate = _SUFFIX_PATTERN.sub("", no_apostrophe)
    return candidate if len(candidate) >= 4 else no_apostrophe


def _extract_location(text: str) -> Tuple[Optional[str], Optional[str]]:
    tokens = re.findall(r"[\wçğıöşüÇĞİÖŞÜ'\u2019]+", text or "")
    city: Optional[str] = None
    district: Optional[str] = None

    for idx, raw_tok in enumerate(tokens):
        base = _clean_location_token(raw_tok)
        low = tr_lower(base)
        if low in TURKISH_PROVINCES:
            city = TURKISH_PROVINCES[low]
            # İl adının hemen ardından ilçe geliyorsa yakala (örn: "Antalya Muratpaşa'dan")
            if idx + 1 < len(tokens):
                next_raw = tokens[idx + 1]
                next_clean = _clean_location_token(next_raw)
                next_low = tr_lower(next_clean)
                if (
                    len(next_clean) >= 3
                    and next_low not in _NON_DISTRICT_TOKENS
                    and next_low not in TURKISH_PROVINCES
                ):
                    district = tr_capitalize(next_clean)
            # Önceki kelime ilçe olabilir (örn: "Muratpaşa Antalya")
            if not district and idx > 0:
                prev_raw = tokens[idx - 1]
                prev_clean = _clean_location_token(prev_raw)
                prev_low = tr_lower(prev_clean)
                if (
                    prev_raw[:1].isupper()
                    and len(prev_clean) >= 3
                    and prev_low not in _NON_DISTRICT_TOKENS
                    and prev_low not in TURKISH_PROVINCES
                ):
                    district = tr_capitalize(prev_clean)
            break

    return city, district


def _detect_device_details(text_low: str) -> Dict[str, Any]:
    """Metinden cihaz adı, alt tip, kategori ve özel teknik ipuçlarını çıkarır."""
    if "tekerlekli sandalye" in text_low or "sandalye" in text_low:
        parts = []
        if "akülü" in text_low or "akulu" in text_low or "elektrikli" in text_low:
            parts.append("Akülü")
        elif "manuel" in text_low:
            parts.append("Manuel")
        if "katlanabilir" in text_low or "katlanır" in text_low:
            parts.append("Katlanabilir")
        sub_type = " ".join(parts) if parts else "Standart"
        return {
            "device_name": "Tekerlekli Sandalye",
            "sub_type": sub_type,
            "category": "Medikal",
            "needs_battery_number": False,
        }

    if "işitme" in text_low or "isitme" in text_low or "pil" in text_low:
        is_battery = "pil" in text_low
        return {
            "device_name": "İşitme Cihazı Pili" if is_battery else "İşitme Cihazı",
            "sub_type": "Pil" if is_battery else "İşitme Desteği",
            "category": "Medikal",
            "needs_battery_number": is_battery,
        }

    if "braille" in text_low or "kabartma" in text_low or "ders kitab" in text_low or "kitap" in text_low:
        return {
            "device_name": "Braille Eğitim Materyali" if "braille" in text_low or "kabartma" in text_low else "Eğitim Kitap Seti",
            "sub_type": "Braille / Kabartma" if "braille" in text_low else "Ders Materyali",
            "category": "Eğitim",
            "needs_battery_number": False,
        }

    if "ekran okuyucu" in text_low or "konuşan saat" in text_low or "konusan saat" in text_low or "tablet" in text_low or "bilgisayar" in text_low or "ses kayıt" in text_low:
        if "konuşan saat" in text_low or "konusan saat" in text_low:
            dev = "Konuşan Saat"
        elif "ekran okuyucu" in text_low:
            dev = "Ekran Okuyucu Yazılımı"
        elif "ses kayıt" in text_low:
            dev = "Ses Kayıt Cihazı"
        else:
            dev = "Erişilebilir Teknoloji Cihazı"
        return {
            "device_name": dev,
            "sub_type": "Sesli / Dijital Destek",
            "category": "Teknoloji",
            "needs_battery_number": False,
        }

    if "baston" in text_low or "rampa" in text_low or "yürüteç" in text_low or "yurutec" in text_low or "walker" in text_low or "koltuk değne" in text_low:
        dev = "Beyaz Baston" if "baston" in text_low else ("Tekerlekli Sandalye Rampası" if "rampa" in text_low else "Yürüteç / Mobilite Desteği")
        return {
            "device_name": dev,
            "sub_type": "Mobilite Desteği",
            "category": "Erişilebilirlik",
            "needs_battery_number": False,
        }

    if "oksijen" in text_low or "tansiyon" in text_low or "şeker ölçüm" in text_low or "seker olcum" in text_low or "hasta yatağ" in text_low or "hasta yatag" in text_low or "nebülizatör" in text_low:
        if "oksijen" in text_low:
            dev = "Oksijen Konsantratörü"
        elif "hasta yata" in text_low:
            dev = "Hasta Yatağı"
        elif "tansiyon" in text_low:
            dev = "Tansiyon Aleti"
        else:
            dev = "Medikal Ölçüm / Bakım Cihazı"
        return {
            "device_name": dev,
            "sub_type": "Evde Bakım / Medikal",
            "category": "Medikal",
            "needs_battery_number": False,
        }

    return {
        "device_name": None,
        "sub_type": None,
        "category": "Diğer",
        "needs_battery_number": False,
    }


def _extract_condition(text_low: str) -> Optional[str]:
    if "hiç kullanılmamış" in text_low or "sıfır" in text_low or "sifir" in text_low or "kutulu" in text_low:
        return "Sıfır / Hiç kullanılmamış"
    if "az kullanılmış" in text_low or "az kullanilmis" in text_low or "çok temiz" in text_low or "cok temiz" in text_low or "temiz" in text_low:
        return "Az kullanılmış / Temiz"
    if "çalışır" in text_low or "calisir" in text_low or "sağlam" in text_low or "saglam" in text_low or "sorunsuz" in text_low:
        return "Çalışır durumda / Sağlam"
    if "arızalı" in text_low or "arizali" in text_low or "bakım" in text_low or "tamir" in text_low:
        return "Bakım / Onarım gerektirir"
    return None


def _parse_with_fallback(
    cleaned_transcript: str,
    listing_type: str,
    current_draft: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """EVREN_API_KEY olmadığında veya ağ hatasında çalışan kural tabanlı Türkçe ayrıştırıcı."""
    draft = dict(current_draft or {})
    specs = dict(draft.get("specs") or {})
    text_low = tr_lower(cleaned_transcript)

    detected = _detect_device_details(text_low)
    device_name = detected["device_name"] or draft.get("device_name")
    sub_type = detected["sub_type"] or draft.get("sub_type")
    category = (
        detected["category"]
        if detected["device_name"] is not None
        else normalize_category(draft.get("category"))
    )

    city, district = _extract_location(cleaned_transcript)
    city = city or draft.get("city")
    district = district or draft.get("district")

    # Kilo bilgisi
    weight_match = re.search(r"\b(\d{2,3})\s*(?:kilo|kg|kilogram)\b", text_low)
    if weight_match:
        specs["kilo_kg"] = int(weight_match.group(1))

    # İşitme cihazı pil numarası (10, 13, 312, 675)
    battery_match = re.search(r"\b(10|13|312|675)\s*(?:numara|no)?\b", text_low)
    if battery_match and (
        "pil" in text_low
        or "numara" in text_low
        or draft.get("device_name") == "İşitme Cihazı Pili"
        or detected["needs_battery_number"]
    ):
        specs["pil_numarasi"] = battery_match.group(1)

    # Aciliyet skoru
    urgency_score = int(draft.get("urgency_score") or 5)
    if any(word in text_low for word in ("çok acil", "cok acil", "hemen", "acil")):
        urgency_score = 9
    elif any(word in text_low for word in ("kısa sürede", "kisa surede", "önemli", "onemli")):
        urgency_score = max(urgency_score, 7)

    # Bağış için ürün durumu
    condition = _extract_condition(text_low) or draft.get("condition")

    # Fiziksel/ek notlar
    notes_list: List[str] = []
    if draft.get("physical_notes"):
        notes_list.append(str(draft["physical_notes"]))
    if "katlanabilir" in text_low or "araba" in text_low or "bagaj" in text_low:
        note = "Araç/taşıma kolaylığı için katlanabilir model tercih ediliyor"
        if note not in notes_list:
            notes_list.append(note)
    physical_notes = "; ".join(notes_list) if notes_list else None

    # Eksik alan tespiti
    missing_fields: List[str] = []
    if not device_name:
        missing_fields.append("cihaz_adi")

    needs_battery_num = (
        detected["needs_battery_number"]
        or device_name == "İşitme Cihazı Pili"
    )
    if needs_battery_num and not specs.get("pil_numarasi"):
        missing_fields.append("pil_numarasi")

    if listing_type == "need" and not city:
        missing_fields.append("konum")

    if listing_type == "donation" and device_name and not condition:
        missing_fields.append("cihaz_durumu")

    # Başlık oluşturma
    loc_prefix = ""
    if city and district:
        loc_prefix = f"{city} {_locative(district)} "
    elif city:
        loc_prefix = f"{_locative(city)} "

    device_label = device_name or "Destek Ekipmanı"
    if specs.get("pil_numarasi") and "Pil" in device_label:
        device_label = f"{specs['pil_numarasi']} Numara {device_label}"
    elif sub_type and sub_type not in ("Standart", "Pil") and sub_type.lower() not in device_label.lower():
        device_label = f"{sub_type} {device_label}"

    if listing_type == "need":
        weight_part = f"{specs['kilo_kg']} kg Hasta İçin " if specs.get("kilo_kg") else ""
        title = f"{loc_prefix}{weight_part}{device_label} İhtiyacı".strip()
    else:
        cond_part = f"{condition} " if condition else ""
        title = f"{loc_prefix}{cond_part}{device_label} Bağışı".strip()

    # Açıklama birleştirme (önceki ham metinlerle)
    prev_raw = (draft.get("raw_notes") or "").strip()
    combined_raw = (
        f"{prev_raw} {cleaned_transcript}".strip()
        if prev_raw and cleaned_transcript not in prev_raw
        else (cleaned_transcript or prev_raw)
    )

    detail_parts = [combined_raw] if combined_raw else []
    if specs.get("kilo_kg") and f"{specs['kilo_kg']}" not in combined_raw:
        detail_parts.append(f"Taşıma kapasitesi/kilo: {specs['kilo_kg']} kg")
    if specs.get("pil_numarasi"):
        detail_parts.append(f"Pil Numarası: {specs['pil_numarasi']}")
    if condition and listing_type == "donation":
        detail_parts.append(f"Ürün Durumu: {condition}")
    if listing_type == "need" and urgency_score >= 8:
        detail_parts.append("Öncelik: Acil talep")

    description = " | ".join(detail_parts) if detail_parts else title

    # Eksik bilgi sorusu (TTS için doğal Türkçe)
    follow_up_question: Optional[str] = None
    if "cihaz_adi" in missing_fields:
        follow_up_question = (
            "Hangi medikal veya erişilebilirlik cihazına ihtiyacınız olduğunu paylaşabilir misiniz?"
            if listing_type == "need"
            else "Bağışlamak istediğiniz ürünün adını ve türünü söyleyebilir misiniz?"
        )
    elif "pil_numarasi" in missing_fields:
        follow_up_question = (
            "Pil talebinizi anladım. Cihazınız kaç numara pil kullanıyor? Örneğin 10, 13, 312 veya 675 numara gibi."
        )
    elif "konum" in missing_fields:
        follow_up_question = "Size en yakın bağışçıyla eşleştirebilmemiz için hangi il ve ilçede olduğunuzu söyler misiniz?"
    elif "cihaz_durumu" in missing_fields:
        follow_up_question = (
            f"{device_label} bağışınız için ürünün durumu nedir? Örneğin sıfır, az kullanılmış veya çalışır durumda gibi."
        )

    # Sesli onay özeti (TTS)
    loc_speech = f"{city} {district} bölgesi için " if (city and district) else (f"{city} bölgesi için " if city else "")
    if listing_type == "need":
        urgency_note = " acil koduyla" if urgency_score >= 8 else ""
        confirmation_speech = (
            f"{loc_speech}{title} talebiniz{urgency_note} hazırlandı. "
            "İletişim ve adres bilgilerinizi kontrol ettikten sonra onaylıyor musunuz?"
        )
    else:
        confirmation_speech = (
            f"{loc_speech}{title} ilanınız hazırlandı. Onaylıyor musunuz?"
        )

    return {
        "engine": "fallback",
        "draft": {
            "title": title[:255],
            "category": category,
            "device_name": device_name,
            "sub_type": sub_type,
            "city": city,
            "district": district,
            "condition": condition,
            "physical_notes": physical_notes,
            "urgency_score": urgency_score,
            "description": description,
            "specs": specs,
            "raw_notes": combined_raw,
        },
        "missing_fields": missing_fields,
        "needs_follow_up": bool(missing_fields),
        "follow_up_question": follow_up_question,
        "confirmation_speech": confirmation_speech,
        "is_complete": len(missing_fields) == 0,
    }


def parse_json_reply(raw_body: Dict[str, Any]) -> Any:
    """EVREN sohbet cevabındaki JSON nesnesini çıkarır; boş veya bozuk cevapta ValueError verir."""
    choices = raw_body.get("choices") or []
    if not choices:
        raise ValueError("EVREN AI boş yanıt döndürdü.")

    message = choices[0].get("message") or {}
    content_text = (message.get("content") or "").strip()
    if not content_text:
        raise ValueError("EVREN AI metin içeriği döndürmedi.")

    # Reasoning modellerin (<think>...</think>) düşünme bloklarını ve kod çitlerini temizle
    content_text = re.sub(r"<think>[\s\S]*?</think>", "", content_text, flags=re.IGNORECASE).strip()
    if "```json" in content_text:
        content_text = content_text.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in content_text:
        content_text = content_text.split("```", 1)[1].split("```", 1)[0].strip()

    json_match = re.search(r"\{[\s\S]*\}", content_text)
    if json_match:
        content_text = json_match.group(0)

    return json.loads(content_text)


def _call_evren(
    cleaned_transcript: str,
    listing_type: str,
    api_key: str,
    model: str = "auto",
    base_url: str = "https://evren-llmapi.ssyz.org.tr/v1",
    current_draft: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """
    SSB EVREN AI (OpenAI uyumlu yerli bulut LLM REST API) servisini çağırır.
    Veriler Türkiye sınırları dışına çıkmaz ve gönderim öncesi PII maskelemesi uygulanmıştır.
    """
    role_context = (
        "Engelli veya yaşlı bir bireyin İHTİYAÇ TALEBİ (listing_type='need')"
        if listing_type == "need"
        else "Bir bağışçının BAĞIŞ İLANI (listing_type='donation')"
    )

    schema_keys_desc = (
        '{"title": "...", "category": "Medikal|Erişilebilirlik|Eğitim|Teknoloji|Diğer", '
        '"device_name": "...|null", "sub_type": "...|null", "city": "...|null", "district": "...|null", '
        '"condition": "...|null", "weight_kg": null, "battery_number": "...|null", '
        '"physical_notes": "...|null", "urgency_score": 5, "description": "...", '
        '"missing_fields": [], "follow_up_question": "...|null", "confirmation_speech": "..."}'
    )

    system_instruction = (
        "Sen 'Umut Bağı' engelsiz dayanışma platformunun sesli erişilebilirlik asistanısın. "
        f"Kullanıcı şu anda {role_context} oluşturuyor. "
        "Verilen KVKK maskeli Türkçe konuşma metninden ve varsa önceki taslaktan yapılandırılmış ilan verisi çıkar. "
        "Yalnızca geçerli bir JSON nesnesi döndür, başka hiçbir metin ekleme.\n"
        f"JSON Şeması: {schema_keys_desc}\n"
        "Kurallar:\n"
        "1) category alanı sadece şunlardan biri olmalı: Medikal, Erişilebilirlik, Eğitim, Teknoloji, Diğer.\n"
        "2) İşitme cihazı pili talep ediliyorsa ve pil numarası (10, 13, 312, 675) belirtilmemişse missing_fields içine 'pil_numarasi' ekle ve follow_up_question içinde kibarca pil numarasını sor.\n"
        "3) İhtiyaç talebinde il (city) eksikse missing_fields içine 'konum' ekle ve il/ilçeyi sor.\n"
        "4) Bağış ilanında cihazın durumu (sıfır, az kullanılmış, çalışır durumda vb.) eksikse missing_fields içine 'cihaz_durumu' ekle ve sor.\n"
        "5) Cihaz türü hiç anlaşılamıyorsa missing_fields içine 'cihaz_adi' ekle ve sor.\n"
        "6) confirmation_speech, görme engelli kullanıcıya sesli (TTS) okunacak kısa, net ve kibar Türkçe özet olmalı."
    )

    user_prompt = json.dumps(
        {
            "listing_type": listing_type,
            "current_draft": current_draft or {},
            "new_transcript": cleaned_transcript,
        },
        ensure_ascii=False,
    )

    payload = {
        "model": model or "auto",
        "messages": [
            {"role": "system", "content": system_instruction},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.1,
        "max_tokens": 500,
        "response_format": {"type": "json_object"},
    }

    endpoint = f"{(base_url or 'https://evren-llmapi.ssyz.org.tr/v1').rstrip('/')}/chat/completions"
    req = urllib.request.Request(
        endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
            "User-Agent": "UmutBagi/1.0",
            "Accept": "application/json",
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=15, context=_build_ssl_context()) as resp:
        raw_body = json.loads(resp.read().decode("utf-8"))

    parsed = parse_json_reply(raw_body)
    missing_fields = [str(f) for f in (parsed.get("missing_fields") or []) if f]
    specs: Dict[str, Any] = dict((current_draft or {}).get("specs") or {})
    if parsed.get("weight_kg") is not None:
        specs["kilo_kg"] = parsed["weight_kg"]
    if parsed.get("battery_number"):
        specs["pil_numarasi"] = str(parsed["battery_number"])

    prev_raw = ((current_draft or {}).get("raw_notes") or "").strip()
    combined_raw = (
        f"{prev_raw} {cleaned_transcript}".strip()
        if prev_raw and cleaned_transcript not in prev_raw
        else (cleaned_transcript or prev_raw)
    )

    return {
        "engine": "evren",
        "draft": {
            "title": (parsed.get("title") or "Sesli İlan Taslağı")[:255],
            "category": normalize_category(parsed.get("category")),
            "device_name": parsed.get("device_name"),
            "sub_type": parsed.get("sub_type"),
            "city": parsed.get("city"),
            "district": parsed.get("district"),
            "condition": parsed.get("condition"),
            "physical_notes": parsed.get("physical_notes"),
            "urgency_score": max(1, min(10, int(parsed.get("urgency_score") or 5))),
            "description": parsed.get("description") or combined_raw,
            "specs": specs,
            "raw_notes": combined_raw,
        },
        "missing_fields": missing_fields,
        "needs_follow_up": len(missing_fields) > 0,
        "follow_up_question": parsed.get("follow_up_question"),
        "confirmation_speech": parsed.get("confirmation_speech")
        or f"{parsed.get('title', 'İlanınız')} hazırlandı. Onaylıyor musunuz?",
        "is_complete": len(missing_fields) == 0,
    }


def analyze_voice_transcript(
    transcript: str,
    listing_type: str,
    current_draft: Optional[Dict[str, Any]] = None,
    api_key: Optional[str] = None,
    model: str = "auto",
    base_url: str = "https://evren-llmapi.ssyz.org.tr/v1",
) -> Dict[str, Any]:
    """
    Sesli konuşma metnini (STT çıktısı) yapılandırılmış ilan taslağına dönüştürür.
    KVKK gereği hassas kişisel verileri maskeler; EVREN_API_KEY mevcutsa SSB EVREN AI
    OpenAI uyumlu yerli bulut API'sini, değilse veya hata oluşursa yerel Türkçe ayrıştırıcıyı kullanır.
    """
    cleaned_transcript, pii_redacted = redact_pii(transcript.strip())
    if current_draft is not None:
        current_draft = _redact_draft(_sanitize_draft(current_draft))

    result: Optional[Dict[str, Any]] = None
    fallback_used_on_error = False

    if api_key and api_key.strip():
        try:
            result = _call_evren(
                cleaned_transcript=cleaned_transcript,
                listing_type=listing_type,
                api_key=api_key.strip(),
                model=model or "auto",
                base_url=base_url or "https://evren-llmapi.ssyz.org.tr/v1",
                current_draft=current_draft,
            )
        except (OSError, http.client.HTTPException, ValueError, TypeError, AttributeError, KeyError, IndexError):
            fallback_used_on_error = True

    if result is None:
        result = _parse_with_fallback(
            cleaned_transcript=cleaned_transcript,
            listing_type=listing_type,
            current_draft=current_draft,
        )

    result["listing_type"] = listing_type
    result["pii_redacted"] = pii_redacted
    result["fallback_on_error"] = fallback_used_on_error
    return result


_TR_DIGITS = {
    "sıfır": 0,
    "sifir": 0,
    "bir": 1,
    "iki": 2,
    "üç": 3,
    "uc": 3,
    "dört": 4,
    "dort": 4,
    "beş": 5,
    "bes": 5,
    "altı": 6,
    "alti": 6,
    "yedi": 7,
    "sekiz": 8,
    "dokuz": 9,
}

_TR_TENS = {
    "on": 10,
    "yirmi": 20,
    "otuz": 30,
    "kırk": 40,
    "kirk": 40,
    "elli": 50,
    "altmış": 60,
    "altmis": 60,
    "yetmiş": 70,
    "yetmis": 70,
    "seksen": 80,
    "doksan": 90,
}


def normalize_spoken_phone(text: str) -> Optional[str]:
    """
    Rakamları veya Türkçe sesli okunan sayıları ('sıfır beş yüz otuz iki...')
    standart Türkiye telefon numarasına dönüştürür.
    """
    raw = (text or "").strip()
    if not raw:
        return None

    # Önce doğrudan rakam dizisi yakalamayı dene
    direct_match = _PHONE_PATTERN.search(raw)
    if direct_match:
        digits = re.sub(r"\D", "", direct_match.group(0))
        if digits.startswith("90") and len(digits) == 12:
            digits = "0" + digits[2:]
        elif digits.startswith("5") and len(digits) == 10:
            digits = "0" + digits
        if len(digits) == 11:
            return f"{digits[:4]} {digits[4:7]} {digits[7:9]} {digits[9:11]}"
        return digits

    tokens = re.findall(r"[a-zçğıöşü0-9]+", tr_lower(raw))
    collected: List[str] = []
    current_group: Optional[int] = None

    def flush_group():
        nonlocal current_group
        if current_group is not None:
            collected.append(str(current_group))
            current_group = None

    for tok in tokens:
        if tok.isdigit():
            flush_group()
            collected.append(tok)
        elif tok in _TR_DIGITS:
            val = _TR_DIGITS[tok]
            if val == 0:
                flush_group()
                collected.append("0")
            elif current_group is not None and current_group % 10 == 0 and current_group > 0:
                current_group += val
            else:
                flush_group()
                current_group = val
        elif tok in ("yüz", "yuz"):
            if current_group is not None and 1 <= current_group <= 9:
                current_group *= 100
            else:
                flush_group()
                current_group = 100
        elif tok in _TR_TENS:
            val = _TR_TENS[tok]
            if current_group is not None and current_group % 100 == 0:
                current_group += val
            else:
                flush_group()
                current_group = val
        else:
            flush_group()

    flush_group()
    digits = "".join(collected)
    if digits.startswith("90") and len(digits) >= 12:
        digits = "0" + digits[2:12]
    elif digits.startswith("5") and len(digits) == 10:
        digits = "0" + digits

    if len(digits) >= 10:
        digits = digits[:11]
        if len(digits) == 11 and digits.startswith("05"):
            return f"{digits[:4]} {digits[4:7]} {digits[7:9]} {digits[9:11]}"
        return digits
    return None


def normalize_spoken_email(text: str) -> Optional[str]:
    """Konuşma metninden ('ayşe nokta demir et gmail nokta com' dahil) e-posta çıkarır."""
    raw = (text or "").strip()
    if not raw:
        return None

    direct = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", raw)
    if direct:
        # E-posta ASCII'dir; tr_lower "GMAIL" -> "gmaıl" dönüşümüyle adresi bozar
        return direct.group(0).lower()

    low = tr_lower(raw)
    # Türkçe karakterleri e-posta adayı için sadeleştir
    trans = str.maketrans("çğıöşü", "cgiosu")
    norm = low.translate(trans)
    norm = re.sub(r"\b(kuyruklu a|et isareti|at isareti|et|at)\b", "@", norm)
    norm = re.sub(r"\b(nokta|dot)\b", ".", norm)
    norm = re.sub(r"\b(alt tire|alttire|underscore)\b", "_", norm)
    norm = re.sub(r"\b(tire|eksi)\b", "-", norm)
    # @ ve . çevresindeki boşlukları birleştir
    norm = re.sub(r"\s*@\s*", "@", norm)
    norm = re.sub(r"\s*\.\s*", ".", norm)
    norm = re.sub(r"\s*_\s*", "_", norm)
    norm = re.sub(r"\s*-\s*", "-", norm)
    # Kullanıcı adı içindeki olası boşlukları (örn: "ayse demir@gmail.com" -> "aysedemir@gmail.com" ya da son 1-2 parça)
    match = re.search(r"([a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,})", norm)
    if match:
        return match.group(1)
    return None


_NAME_STOP_PREFIXES = (
    "ihtiya", "bağış", "destek", "engel", "yardım", "hasta", "görme", "işitme", "ortopedik", "tekerlekli",
    "kayıt", "kaydol", "hesap", "telefon", "numara", "adres", "mail", "posta", "bir", "ve", "olarak",
)


def _extract_name_from_registration(text: str) -> Optional[str]:
    patterns = [
        r"\b(?:benim\s+adım|adım|ismim)\s+([^\W\d_]+(?:\s+[^\W\d_]+){1,2})",
        r"\bben\s+([^\W\d_]+(?:\s+[^\W\d_]+){1,2})",
    ]
    for pat in patterns:
        m = re.search(pat, text or "", re.IGNORECASE)
        if m:
            filtered = []
            for w in m.group(1).split():
                if tr_lower(w).startswith(_NAME_STOP_PREFIXES):
                    break
                filtered.append(tr_capitalize(w))
            if filtered:
                return " ".join(filtered)
    return None


_ADDRESS_MARKER = re.compile(
    r"(?<!posta )(?<!mail )\b(?:(?:açık|teslimat|ev|tam)\s+)*adres(?:im|imiz|i)?\b\s*(?:ise\b)?[\s:,]*", re.IGNORECASE
)
# Adresin ardından söylenen başka bir bilgi adrese karışmaz
_NEXT_FIELD_MARKER = re.compile(
    r"[\s,.;]*\b(?:ve\s+)?(?:cep\s+telefon|telefon|(?:cep\s+)?numaram\b|e[- ]?posta|e[- ]?mail|mail|benim\s+adım|adım\b|ismim\b)",
    re.IGNORECASE,
)
_STREET_WORD = re.compile(
    r"\b(?:mahalle\w*|mah\b|sokak|sokağı|sok\b|cadde\w*|cad\b|bulvar\w*|köy\w*|site\w*|apartman\w*|küme\s+ev\w*)",
    re.IGNORECASE,
)


def _split_address(text: str) -> Tuple[Optional[str], str]:
    """Konuşmadaki adresi ve adres dışında kalan metni ayırır."""
    marker = _ADDRESS_MARKER.search(text)
    if marker:
        start, body = marker.start(), marker.end()
    else:
        street = _STREET_WORD.search(text)
        if not street:
            return None, text
        # "adresim" denmediyse adres, il adıyla veya mahalle/sokak adından önceki kelimeyle başlar
        words = [w for w in re.finditer(r"[^\s,]+", text[:street.start()])]
        if not words:
            start = street.start()
        else:
            start = words[-1].start()
            for word in words:
                if tr_lower(_clean_location_token(word.group(0))) in TURKISH_PROVINCES:
                    start = word.start()
                    break
        body = start
    following = _NEXT_FIELD_MARKER.search(text, body)
    end = following.start() if following else len(text)
    address = clean_spoken_address(text[body:end])
    return (address or None), f"{text[:start]} {text[end:]}".strip()


def _spoken_number(words: str) -> Optional[int]:
    """'yüz yirmi beş' gibi söylenen küçük sayıları rakama çevirir."""
    total = 0
    for word in tr_lower(words).split():
        if word in ("yüz", "yuz"):
            total = (total or 1) * 100
        elif word in _TR_TENS:
            total += _TR_TENS[word]
        elif word in _TR_DIGITS:
            total += _TR_DIGITS[word]
        else:
            return None
    return total


_NUMBER_WORD = "(?:" + "|".join(sorted({*_TR_DIGITS, *_TR_TENS, "yüz", "yuz"}, key=len, reverse=True)) + ")"
_ADDRESS_NUMBER = re.compile(
    rf"\b(kapı\s+numarası|kapı\s+no|numarası|numara|no|daire|kat)\b\s*[:.]?\s*(\d+(?:\s*/\s*\d+)?[a-z]?\b|{_NUMBER_WORD}(?:\s+{_NUMBER_WORD})*\b)",
    re.IGNORECASE,
)


def clean_spoken_address(text: str) -> str:
    """Söylenen adresi yazılı biçime yaklaştırır: 'numara beş daire üç' -> 'No: 5 Daire: 3'."""

    def write_number(match):
        label = tr_lower(match.group(1))
        label = {"daire": "Daire", "kat": "Kat"}.get(label, "No")
        value = match.group(2)
        if not value[0].isdigit():
            number = _spoken_number(value)
            value = str(number) if number is not None else value
        return f"{label}: {value}"

    cleaned = re.sub(r"\s+", " ", text or "").strip(" ,.;:")
    cleaned = re.sub(r"^(?:(?:şey|evet|tamam|ee+|ıı+)\b[\s,]*)+", "", cleaned, flags=re.IGNORECASE)
    return _ADDRESS_NUMBER.sub(write_number, cleaned)


def _parse_mobile(text: str) -> Optional[str]:
    return normalize_mobile(normalize_spoken_phone(text) or "")


def _detect_role(low: str, answering: bool) -> Optional[str]:
    donor = ["bağışçı", "bagisci", "destekçi", "destekci", "bağış yap", "bagis yap", "bağışla", "yardım et",
             "yardim et", "destek ol", "karşıla"]
    needs = ["ihtiyaç", "ihtiyac", "engelli", "hasta", "tekerlekli", "görme", "işitme", "ortopedik"]
    if answering:
        donor += ["bağış", "bagis", "destek", "yardım"]
    if any(k in low for k in donor):
        return "donor"
    return "disabled" if any(k in low for k in needs) else None


def analyze_voice_registration(transcript: str, current_draft: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """
    Sesli kayıt asistanı: konuşma metninden ad soyad, rol, telefon ve (ihtiyaç sahibinde) adresi çıkarır,
    eksik alan varsa sorusunu üretir. E-posta sorulmaz; kişi kendisi söylerse eklenir.
    Ham kişisel veriler harici yapay zekâ hizmetine gönderilmez, ayrıştırma tamamen yereldir.
    """
    raw = (transcript or "").strip()
    draft = {
        key: value for key, value in (current_draft or {}).items() if value is None or isinstance(value, str)
    }
    awaiting = draft.get("awaiting_field")
    name, role, email = draft.get("name"), draft.get("role"), draft.get("email")
    phone, address = normalize_mobile(draft.get("phone")), draft.get("address")

    if awaiting in ("adres", "adres_detay", "adres_il"):
        # Adres sorulduysa cevabın tamamı adrestir; içindeki "Hastane" veya sayılar başka alana yazılmaz
        spoken, _ = _split_address(raw) if _ADDRESS_MARKER.search(raw) else (clean_spoken_address(raw), "")
        if awaiting == "adres" or not address or (_STREET_WORD.search(address) and _STREET_WORD.search(spoken or "")):
            address = spoken
        elif spoken:
            address = f"{address}, {spoken}" if awaiting == "adres_il" else f"{spoken}, {address}"
    else:
        spoken_address, rest = _split_address(raw)
        address = spoken_address or address
        low = tr_lower(rest)

        # Dolu bir alan, kişi onu açıkça yeniden söylemedikçe değişmez
        if not name or re.search(r"\b(?:adım|ismim)\b", low):
            name = _extract_name_from_registration(rest) or name
        if not name and awaiting == "ad_soyad":
            words = [w for w in re.findall(r"[^\W\d_]{2,}", rest) if tr_lower(w) not in ("ben", "benim", "adım", "ismim")]
            if 1 <= len(words) <= 4:
                name = " ".join(tr_capitalize(w) for w in words)

        if not role or awaiting == "rol" or re.search(r"ihtiyaç sahibi|bağışçı", low):
            role = _detect_role(low, awaiting == "rol") or role
        email = normalize_spoken_email(rest) or email
        if not phone or re.search(r"telefon|numara", low):
            phone = _parse_mobile(rest) or phone

    missing_fields: List[str] = []
    if not name:
        missing_fields.append("ad_soyad")
    if not role:
        missing_fields.append("rol")
    if not phone:
        missing_fields.append("telefon")
    if role == "disabled":
        if not address:
            missing_fields.append("adres")
        else:
            # Eksik parça bir kez sorulur; tanıyamadığımız bir yazım kişiyi döngüye sokmaz
            if awaiting not in ("adres_detay", "adres_il") and not _STREET_WORD.search(address):
                missing_fields.append("adres_detay")
            if awaiting != "adres_il" and not _extract_location(address)[0]:
                missing_fields.append("adres_il")
    else:
        address = None if role == "donor" else address

    awaiting_field = missing_fields[0] if missing_fields else None
    follow_up_question = {
        "ad_soyad": "Adınızı ve soyadınızı öğrenebilir miyim?",
        "rol": "Platforma ihtiyaç sahibi olarak mı yoksa bağışçı olarak mı katılmak istiyorsunuz?",
        "telefon": (
            "Numarayı tam anlayamadım. 05 ile başlayan cep telefonunuzu tekrar söyler misiniz?"
            if awaiting == "telefon"
            else "Cep telefonu numaranızı söyler misiniz? Hesabınıza bu numarayla gireceksiniz."
        ),
        "adres": "Eşyanın geleceği adresi söyler misiniz? Mahalle, sokak, kapı numarası, ilçe ve il.",
        "adres_detay": "Mahalle, sokak ve kapı numarasını da söyler misiniz?",
        "adres_il": "Bu adres hangi il ve ilçede?",
    }.get(awaiting_field)

    role_label = {"disabled": "ihtiyaç sahibi", "donor": "bağışçı"}.get(role, "")
    confirmation_speech = (
        f"Sayın {name or 'kullanıcı'}, {role_label} olarak kaydınız hazırlandı. Telefonunuz {phone or ''}. "
        + (f"Adresiniz {address}. " if address else "")
        + "Yanlış varsa kutulardan düzeltebilirsiniz. Doğruysa parolanızı yazın ve Hesap aç düğmesine basın."
    )

    return {
        "engine": "local",
        "draft": {
            "name": name,
            "role": role,
            "email": email,
            "phone": phone,
            "address": address,
            "awaiting_field": awaiting_field,
        },
        "missing_fields": missing_fields,
        "needs_follow_up": len(missing_fields) > 0,
        "follow_up_question": follow_up_question,
        "confirmation_speech": confirmation_speech,
        "is_complete": len(missing_fields) == 0,
    }
