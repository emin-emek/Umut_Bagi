"""
Cihaz türüne göre ilanda sorulan kısa sorular ve iki tarafın cevaplarının karşılaştırılması.

İhtiyaç sahibi neye ihtiyacı olduğunu, bağışçı elindekini aynı sorularla anlatır. `donor_only` alanlar kişinin bedeniyle
ilgilidir (kilo, genişlik): ihtiyaç sahibine sorulmaz ve ondan saklanmaz. Yalnızca bağışçı eşyasını tarif ederken yazar.
"""
import json
from dataclasses import dataclass

OTHER_DEVICE = "other"


@dataclass(frozen=True)
class SpecField:
    key: str
    short: str
    need_question: str
    offer_question: str
    options: tuple = ()
    minimum: int = 0
    maximum: int = 0
    unit: str = ""
    donor_only: bool = False
    hint: str = ""


POWER = SpecField("power", "akülü mü manuel mi", "Akülü mü, manuel mi olsun?", "Akülü mü, manuel mi?",
                  (("manuel", "Manuel"), ("akulu", "Akülü")))
SIZE = SpecField("size", "boyu", "Hangi boy olsun?", "Hangi boy?",
                 (("yetiskin", "Yetişkin boyu"), ("cocuk", "Çocuk boyu")))
WIDTH = SpecField("width", "oturma genişliği", "", "Oturma genişliği kaç cm?",
                  minimum=20, maximum=80, unit="cm", donor_only=True,
                  hint="Oturulan yerin iki kol dayanağı arası.")
CAPACITY = SpecField("capacity", "taşıma sınırı", "", "En fazla kaç kilo taşıyor?",
                     minimum=10, maximum=500, unit="kg", donor_only=True, hint="Ürünün etiketinde yazar.")
FOLDING = SpecField("folding", "katlanması", "Katlanması şart mı?", "Katlanıyor mu?",
                    (("evet", "Evet"), ("hayir", "Hayır")))
BATTERY = SpecField("battery", "pil numarası", "Kaç numara pil?", "Kaç numara pil?",
                    (("10", "10"), ("13", "13"), ("312", "312"), ("675", "675")))

DEVICE_FIELDS = {
    "wheelchair": (POWER, SIZE, WIDTH, CAPACITY, FOLDING),
    "shower_chair": (CAPACITY,),
    "walker": (SIZE, CAPACITY, FOLDING),
    "crutch": (SIZE, CAPACITY),
    "cane": (CAPACITY, FOLDING),
    "white_cane": (FOLDING,),
    "hospital_bed": (POWER, CAPACITY),
    "ramp": (CAPACITY,),
    "hearing_battery": (BATTERY,),
}


def fields_for(device_key):
    return DEVICE_FIELDS.get(device_key, ())


def parse_specs(device_key, raw, is_need=False):
    """İstemciden gelen cevapları denetler; (cevaplar, hata metni) döndürür. Boş cevap "bilmiyorum" demektir."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw) if raw.strip() else {}
        except ValueError:
            return {}, "Cihaz bilgileri okunamadı. Sayfayı yenileyip tekrar deneyin."
    if not isinstance(raw, dict):
        return {}, "Cihaz bilgileri okunamadı. Sayfayı yenileyip tekrar deneyin."
    values = {}
    for field in fields_for(device_key):
        if is_need and field.donor_only:
            continue
        value = raw.get(field.key)
        value = "" if value is None or isinstance(value, bool) else str(value).strip()
        if not value:
            continue
        if field.options:
            if value not in dict(field.options):
                return {}, f"Seçim geçersiz: {field.offer_question}"
            values[field.key] = value
        else:
            if not (value.isascii() and value.isdigit()) or not field.minimum <= int(value) <= field.maximum:
                return {}, (f"{field.offer_question} Rakamla yazın "
                            f"({field.minimum} ile {field.maximum} {field.unit} arası).")
            values[field.key] = int(value)
    return values, None


def is_required(field, need_values):
    """İhtiyaç sahibi bu özelliği şart koşmuş mu?"""
    value = need_values.get(field.key)
    return value is not None and not (field.key == "folding" and value == "hayir")


def fits(field, wanted, offered):
    if field.key == "battery":
        # Metinden okunan ilanlarda birden çok numara geçebilir
        return bool(_as_set(wanted) & _as_set(offered))
    return offered == wanted


def _as_set(value):
    return set(value) if isinstance(value, (set, frozenset)) else {value}


def compare(device_key, need_values, offer_values):
    """Şart koşulan özelliklerden (uymayanlar, bilinmeyenler) listesini döndürür."""
    conflicts, unknown = [], []
    for field in fields_for(device_key):
        if not is_required(field, need_values):
            continue
        offered = offer_values.get(field.key)
        if offered is None:
            unknown.append(field)
        elif not fits(field, need_values[field.key], offered):
            conflicts.append(field)
    return conflicts, unknown


def describe(device_key, values, is_need):
    """Cevapları ilanda gösterilecek kısa ifadelere çevirir."""
    parts = []
    for field in fields_for(device_key):
        value = values.get(field.key)
        if value is None or (is_need and field.donor_only):
            continue
        if field.key == "folding":
            if value == "evet":
                parts.append("Katlanır olmalı" if is_need else "Katlanır")
            elif not is_need:
                parts.append("Katlanmaz")
        elif field.key == "capacity":
            parts.append(f"En fazla {value} kg taşır")
        elif field.key == "width":
            parts.append(f"Oturma genişliği {value} cm")
        elif field.key == "battery":
            parts.append(f"{value} numara")
        else:
            parts.append(dict(field.options)[value])
    return parts


def remove_measurements(specs_text):
    """Eski ihtiyaç ilanlarında kalan kilo ve genişlik cevaplarını siler; değişiklik yoksa None döndürür."""
    values = json.loads(specs_text)
    kept = {key: value for key, value in values.items() if key not in (WIDTH.key, CAPACITY.key)}
    return json.dumps(kept) if kept != values else None


def form_schema(device_types, categories=None):
    """Formların kullandığı soru listesi (JSON'a çevrilir); `categories` cihazın ilan kategorisidir."""
    return {
        device.key: {
            "label": device.label,
            "category": (categories or {}).get(device.key, "Medikal"),
            "fields": [
                {
                    "key": f.key, "need": f.need_question, "offer": f.offer_question, "options": f.options,
                    "min": f.minimum, "max": f.maximum, "unit": f.unit, "hint": f.hint, "donor_only": f.donor_only,
                }
                for f in fields_for(device.key)
            ],
        }
        for device in device_types
    }
