"""
İhtiyaç ilanlarına uyan bağış ilanlarını bulur ve nedenini düz Türkçe açıklar.

Kurallar bilerek sade ve okunabilirdir: sağlık verisi kullanılmaz, yalnızca iki ilanın kendi metni karşılaştırılır.
Emin olunamayan durumda öneri yapılmaz; ilanda yazmayan bilgi uyarı olarak gösterilir. Kararı hep kişi verir.
"""
import re
from dataclasses import dataclass, field
from datetime import timedelta

from flask import current_app
from sqlalchemy.orm import joinedload

from app import db
from app.models.listing import Listing
from app.models.report import utc_now
from app.services.voice_assistant import tr_lower

_ASCII = str.maketrans("çğıöşüâîû", "cgiosuaiu")


@dataclass(frozen=True)
class DeviceType:
    key: str
    label: str
    pattern: str
    bears_weight: bool = False
    advice: str = ""


# Sıra önemlidir: "tekerlekli sandalye rampası" sandalye değil rampadır
DEVICE_TYPES = (
    DeviceType("hearing_battery", "işitme cihazı pili", r"isitme\w*(\s+\w+){0,2}\s+pil"),
    DeviceType("ramp", "rampa", r"\brampa", bears_weight=True),
    DeviceType("shower_chair", "banyo sandalyesi", r"\b(banyo|dus|tuvalet|klozet)\w*\s+(\w+\s+)?sandalye",
               bears_weight=True),
    DeviceType("wheelchair", "tekerlekli sandalye",
               r"tekerlekli\s+sandalye|\b(akulu|manuel|elektrikli)\s+(\w+\s+)?sandalye", bears_weight=True),
    DeviceType("hearing_aid", "işitme cihazı", r"isitme\s+cihaz",
               advice="İşitme cihazı kişiye göre ayarlanır. Kullanmadan önce bir odyoloji uzmanına danışın."),
    DeviceType("white_cane", "beyaz baston", r"beyaz\s+baston"),
    DeviceType("walker", "yürüteç", r"\byurutec|\bwalker|\brolator", bears_weight=True),
    DeviceType("crutch", "koltuk değneği", r"koltuk\s+degne|\bkanedyen", bears_weight=True),
    DeviceType("cane", "baston", r"\bbaston", bears_weight=True),
    DeviceType("air_mattress", "havalı yatak", r"havali\s+yata"),
    DeviceType("hospital_bed", "hasta yatağı", r"hasta\s+(yata|karyola)", bears_weight=True),
    DeviceType("oxygen", "oksijen cihazı", r"\boksijen",
               advice="Bu cihaz doktor önerisiyle kullanılır. Kabul etmeden önce doktorunuza danışın."),
    DeviceType("nebulizer", "nebülizatör", r"\bnebuliz",
               advice="Bu cihaz doktor önerisiyle kullanılır. Kabul etmeden önce doktorunuza danışın."),
    DeviceType("blood_pressure", "tansiyon aleti", r"\btansiyon"),
    DeviceType("braille", "Braille materyali", r"\bbraille|\bkabartma"),
    DeviceType("talking_watch", "konuşan saat", r"konusan\s+saat"),
    DeviceType("screen_reader", "ekran okuyucu", r"ekran\s+okuyucu"),
    DeviceType("voice_recorder", "ses kayıt cihazı", r"ses\s+kayit"),
    DeviceType("tablet", "tablet", r"\btablet"),
    DeviceType("computer", "bilgisayar", r"\bbilgisayar|\blaptop"),
)

# Eşya değil hizmet veya parça arayan ilanlar: "sandalye bakım desteği", "sandalye aküsü"
_NOT_A_DEVICE = re.compile(
    r"\b(tamir|onarim|seslendir|refakat)|\bbakim\w*\s+deste[kg]|"
    r"sandalye\w*\s+(aku(su|leri|)\b|batarya|sarj|minder|lasti|tekerleg|yedek)"
)
_POWERED = re.compile(r"\b(akulu|elektrikli|motorlu)\b(?!\s+(degil|olmayan|olmasin))")
_MANUAL = re.compile(r"\bmanuel\b|\belle\s+itilen|\b(akulu|elektrikli|motorlu)\s+(degil|olmayan|olmasin)")
_FOLDING = re.compile(r"\bkatlan(ir|iyor|abilir|abiliyor)\b(?!\s+(degil|olmayan))")
_CHILD = re.compile(r"\bcocuk\s+(boy|tipi|icin|tekerlekli|sandalye)|\bcocugum|\bpediatrik")
_BATTERY_SIZE = re.compile(r"\b(10|13|312|675)\b")


@dataclass
class Suitability:
    device: DeviceType
    score: int = 0
    reasons: list = field(default_factory=list)
    warnings: list = field(default_factory=list)


def _fold(text):
    return tr_lower(text or "").translate(_ASCII)


def detect_device(title, description=""):
    """İlandaki cihazın türünü döndürür; hizmet, parça veya belirsiz ilanda None."""
    folded_title = _fold(title)
    if _NOT_A_DEVICE.search(folded_title):
        return None
    for device in DEVICE_TYPES:
        if re.search(device.pattern, folded_title):
            return device
    # Başlık söylemiyorsa açıklamaya bakılır; birden çok cihaz geçiyorsa tahmin edilmez
    folded_description = _fold(description)
    if _NOT_A_DEVICE.search(folded_description):
        return None
    found = []
    for device in DEVICE_TYPES:
        if re.search(device.pattern, folded_description):
            found.append(device)
            folded_description = re.sub(device.pattern, " ", folded_description)
    return found[0] if len(found) == 1 else None


def _power(text):
    powered, manual = bool(_POWERED.search(text)), bool(_MANUAL.search(text))
    if powered == manual:
        return None  # yazmıyor veya "akülü ya da manuel fark etmez"
    return "akülü" if powered else "manuel"


def check_suitability(need, donation):
    """Bağış ihtiyaca uyuyorsa gerekçeli sonucu, uymuyorsa None döndürür."""
    device = detect_device(need.title, need.description)
    offered = detect_device(donation.title, donation.description)
    if device is None or offered is None or device.key != offered.key:
        return None

    need_text = _fold(f"{need.title} {need.description}")
    donation_text = _fold(f"{donation.title} {donation.description}")
    result = Suitability(device=device)

    if device.key == "wheelchair":
        wanted, given = _power(need_text), _power(donation_text)
        if wanted and given and wanted != given:
            return None
        if wanted and given:
            result.reasons.append(f"İstediğiniz gibi {given}")
            result.score += 3
        elif wanted:
            result.warnings.append("Akülü mü manuel mi olduğu ilanda yazmıyor.")
        if _FOLDING.search(need_text):
            if _FOLDING.search(donation_text):
                result.reasons.append("Katlanabiliyor")
                result.score += 2
            else:
                result.warnings.append("Katlanıp katlanmadığı ilanda yazmıyor.")
        wants_child, is_child = bool(_CHILD.search(need_text)), bool(_CHILD.search(donation_text))
        if wants_child and is_child:
            result.reasons.append("Çocuk boyu")
            result.score += 2
        elif is_child:
            result.warnings.append("Bu, çocuk boyu bir ürün.")
        elif wants_child:
            result.warnings.append("Çocuk boyu olup olmadığı ilanda yazmıyor.")

    if device.key == "hearing_battery":
        wanted, given = set(_BATTERY_SIZE.findall(need_text)), set(_BATTERY_SIZE.findall(donation_text))
        if wanted and given:
            if not wanted & given:
                return None
            result.reasons.append("Pil numarası aynı")
            result.score += 3
        else:
            result.warnings.append("Pil numarasının cihazınıza uyduğunu kontrol edin.")

    if need.city and donation.city and _fold(need.city).strip() == _fold(donation.city).strip():
        result.reasons.append(f"Sizinle aynı ilde: {donation.city}")
        result.score += 4
    if device.bears_weight:
        if donation.max_weight_kg:
            result.reasons.append(f"En fazla {donation.max_weight_kg} kilo taşıyor")
            result.score += 1
        else:
            result.warnings.append("En fazla kaç kilo taşıdığı ilanda yazmıyor.")
    if device.advice:
        result.warnings.append(device.advice)
    result.score -= len(result.warnings)
    return result


def open_needs(user_id=None):
    """Önerilere açık ihtiyaç ilanları, en uzun süredir bekleyen önce."""
    query = Listing.query.options(joinedload(Listing.creator)).filter_by(
        listing_type="need", status="open", approval_status="approved", fulfilled_by_id=None
    )
    if user_id is not None:
        query = query.filter_by(created_by=user_id)
    return [n for n in query.order_by(Listing.id) if n.creator and n.creator.has_current_verification]


def open_donations():
    return (
        Listing.query.options(joinedload(Listing.creator))
        .filter_by(listing_type="donation", status="open", approval_status="approved")
        .order_by(Listing.id)
        .all()
    )


def holding_need(donation, now=None):
    """Bağış şu an sırayla birine ayrılmışsa onun ihtiyaç ilanını, herkese açıksa None döndürür."""
    if donation.listing_type != "donation" or donation.status != "open" or not donation.offered_at:
        return None
    if (now or utc_now()) >= hold_ends_at(donation):
        return None
    need = db.session.get(Listing, donation.offer_history[-1]) if donation.offer_history else None
    if (
        need is None or need.status != "open" or need.approval_status != "approved"
        or need.fulfilled_by_id is not None or need.has_dismissed(donation.id)
        or not need.creator.has_current_verification
    ):
        return None
    return need


def hold_ends_at(donation):
    return donation.offered_at + timedelta(hours=current_app.config["SUGGESTION_HOLD_HOURS"])


def refresh_offers(now=None):
    """
    Boştaki bağışları en uzun süredir bekleyenden başlayarak sırayla ayırır (commit çağıran işleme aittir).
    SUGGESTION_MAX_HOLDS kişi cevap vermezse bağış kimseye ayrılmaz, herkese açık kalır.
    """
    now = now or utc_now()
    asked_needs, free_donations = set(), []
    for donation in open_donations():
        need = holding_need(donation, now)
        if need is not None:
            asked_needs.add(need.id)
        elif len(donation.offer_history) < current_app.config["SUGGESTION_MAX_HOLDS"]:
            free_donations.append(donation)
    if not free_donations:
        return 0
    waiting = [need for need in open_needs() if need.id not in asked_needs]
    offers = find_suggestions(waiting, free_donations, skip_already_offered=True)
    for need, donation, _ in offers:
        donation.offered_need_ids = ",".join(map(str, [*donation.offer_history, need.id]))
        donation.offered_at = now
    return len(offers)


def find_suggestions(needs, donations, skip_already_offered=False):
    """Her ihtiyaç için en uygun tek bağışı seçer; aynı bağış iki ihtiyaca birden önerilmez."""
    used = set()
    suggestions = []
    for need in needs:
        best = None
        for donation in donations:
            if donation.id in used or need.has_dismissed(donation.id):
                continue
            if skip_already_offered and need.id in donation.offer_history:
                continue
            result = check_suitability(need, donation)
            # Eşit puanda daha uzun süredir bekleyen bağış önce gelir
            if result and (best is None or (result.score, -donation.id) > (best[1].score, -best[0].id)):
                best = (donation, result)
        if best:
            used.add(best[0].id)
            suggestions.append((need, *best))
    return suggestions
