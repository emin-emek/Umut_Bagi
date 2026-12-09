import json
import re
import urllib.error
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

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

_PHONE_PATTERN = re.compile(r"(?:\+?90[\s-]?)?(?:0?5\d{2}[\s-]?\d{3}[\s-]?\d{2}[\s-]?\d{2})")
_TC_PATTERN = re.compile(r"\b[1-9]\d{10}\b")

_SUFFIX_PATTERN = re.compile(
    r"(?:'|\u2019)(?:da|de|ta|te|dan|den|tan|ten|dayım|deyim|tayım|teyim|dıyım|diyim|dım|dim|lı|li|lu|lü|lıyım|liyim|luyum|lüyüm|ya|ye|a|e)$"
    r"|(?:dayım|deyim|tayım|teyim|dıyım|diyim|dan|den|tan|ten|lıyım|liyim|luyum|lüyüm|da|de|ta|te|lı|li|lu|lü)$",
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
}

_GEMINI_RESPONSE_SCHEMA: Dict[str, Any] = {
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
    KVKK uyumu için konuşma metnini harici yapay zekâ servisine göndermeden önce
    telefon numarası ve T.C. Kimlik numarası örüntülerini maskeler.
    """
    redacted = False
    cleaned = text or ""

    if _PHONE_PATTERN.search(cleaned):
        cleaned = _PHONE_PATTERN.sub("[TELEFON_GIZLENDI]", cleaned)
        redacted = True

    if _TC_PATTERN.search(cleaned):
        cleaned = _TC_PATTERN.sub("[KIMLIK_GIZLENDI]", cleaned)
        redacted = True

    return cleaned, redacted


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
    no_apostrophe = stripped.split("'")[0].split("\u2019")[0]
    if tr_lower(no_apostrophe) in TURKISH_PROVINCES:
        return no_apostrophe
    return _SUFFIX_PATTERN.sub("", no_apostrophe)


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
    """GEMINI_API_KEY olmadığında veya ağ hatasında çalışan kural tabanlı Türkçe ayrıştırıcı."""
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
        loc_prefix = f"{city} {district}'da "
    elif city:
        loc_prefix = f"{city}'da "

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


def _call_gemini(
    cleaned_transcript: str,
    listing_type: str,
    api_key: str,
    model: str,
    current_draft: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Gemini Structured Output REST API'sini çağırır."""
    role_context = (
        "Engelli veya yaşlı bir bireyin İHTİYAÇ TALEBİ (listing_type='need')"
        if listing_type == "need"
        else "Bir bağışçının BAĞIŞ İLANI (listing_type='donation')"
    )

    system_instruction = (
        "Sen 'Umut Bağı' engelsiz dayanışma platformunun sesli erişilebilirlik asistanısın. "
        f"Kullanıcı şu anda {role_context} oluşturuyor. "
        "Verilen Türkçe konuşma metninden ve varsa önceki taslaktan yapılandırılmış ilan verisi çıkar. "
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
        "system_instruction": {"parts": [{"text": system_instruction}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "temperature": 0.2,
            "responseMimeType": "application/json",
            "responseSchema": _GEMINI_RESPONSE_SCHEMA,
        },
    }

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )

    with urllib.request.urlopen(req, timeout=12) as resp:
        raw_body = json.loads(resp.read().decode("utf-8"))

    candidates = raw_body.get("candidates") or []
    if not candidates:
        raise ValueError("Gemini API boş yanıt döndürdü.")

    parts = (candidates[0].get("content") or {}).get("parts") or []
    if not parts or not parts[0].get("text"):
        raise ValueError("Gemini API metin parçası içermiyor.")

    parsed = json.loads(parts[0]["text"])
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
        "engine": "gemini",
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
    model: str = "gemini-2.5-flash",
) -> Dict[str, Any]:
    """
    Sesli konuşma metnini (STT çıktısı) yapılandırılmış ilan taslağına dönüştürür.
    KVKK gereği hassas kişisel verileri maskeler; GEMINI_API_KEY mevcutsa Gemini
    Structured Output API'sini, değilse veya hata oluşursa yerel Türkçe ayrıştırıcıyı kullanır.
    """
    cleaned_transcript, pii_redacted = redact_pii(transcript.strip())

    result: Optional[Dict[str, Any]] = None
    fallback_used_on_error = False

    if api_key and api_key.strip():
        try:
            result = _call_gemini(
                cleaned_transcript=cleaned_transcript,
                listing_type=listing_type,
                api_key=api_key.strip(),
                model=model or "gemini-2.5-flash",
                current_draft=current_draft,
            )
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, ValueError, json.JSONDecodeError):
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
