"""
Adresi gizli gönderi: kod üretimi, aşamalar ve anlaşmalı firmanın örnek ürün listesi.

Mağaza bu sürümde denemedir (DEMO_SHOP_ENABLED): ürünler ve fiyatlar örnektir, gerçek para çekilmez.
"""
import re
import secrets
from dataclasses import dataclass, field

from flask import current_app
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.listing import Listing
from app.models.report import utc_now
from app.models.shipment import Shipment
from app.services import device_specs
from app.services.matching import known_values, listing_device
from app.services.notifications import notify
from app.services.report_service import record_audit_log

# Birbirine benzeyen karakterler (0/O, 1/I/L) kullanılmaz; kod elle de yazılabilir
_CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
_CODE_LENGTH = 8


@dataclass(frozen=True)
class Product:
    id: str
    device: str
    name: str
    price_kurus: int
    specs: dict = field(default_factory=dict)


def _wheelchairs():
    for power, label, capacity, price in (("manuel", "Manuel", 120, 850_000), ("akulu", "Akülü", 150, 4_500_000)):
        for width in (41, 45, 49):
            yield Product(
                f"sandalye-{power}-{width}", "wheelchair", f"{label} tekerlekli sandalye, katlanır, {width} cm", price,
                {"power": power, "size": "yetiskin", "width": width, "capacity": capacity, "folding": "evet"},
            )
    yield Product("sandalye-cocuk-33", "wheelchair", "Çocuk boyu manuel tekerlekli sandalye, katlanır, 33 cm", 780_000,
                  {"power": "manuel", "size": "cocuk", "width": 33, "capacity": 60, "folding": "evet"})


PRODUCTS = (
    *_wheelchairs(),
    Product("banyo-sandalyesi", "shower_chair", "Banyo sandalyesi", 180_000, {"capacity": 130}),
    Product("yurutec", "walker", "Katlanır yürüteç", 160_000,
            {"size": "yetiskin", "capacity": 120, "folding": "evet"}),
    Product("koltuk-degnegi", "crutch", "Koltuk değneği, çift", 70_000, {"size": "yetiskin", "capacity": 120}),
    Product("baston", "cane", "Katlanır, ayarlanabilir baston", 45_000, {"capacity": 110, "folding": "evet"}),
    Product("beyaz-baston", "white_cane", "Katlanır beyaz baston", 60_000, {"folding": "evet"}),
    Product("hasta-yatagi", "hospital_bed", "Akülü hasta yatağı", 3_200_000, {"power": "akulu", "capacity": 180}),
    Product("havali-yatak", "air_mattress", "Havalı yatak ve motoru", 320_000),
    Product("tansiyon", "blood_pressure", "Konuşan tansiyon aleti", 150_000),
    Product("rampa", "ramp", "Taşınabilir katlanır rampa", 420_000, {"capacity": 300}),
    Product("braille-seti", "braille", "Braille alfabesi kitap seti", 65_000),
    Product("ses-kayit", "voice_recorder", "Tuşları kabartmalı ses kayıt cihazı", 210_000),
    Product("konusan-saat", "talking_watch", "Konuşan kol saati", 90_000),
    *(Product(f"isitme-pili-{n}", "hearing_battery", f"İşitme cihazı pili, {n} numara, 60 adet", 75_000, {"battery": n})
      for n in ("10", "13", "312", "675")),
)


def is_enabled():
    return bool(current_app.config.get("DEMO_SHOP_ENABLED"))


def codes_enabled():
    """UB kodlu gönderim: deneme mağazası açıkken veya bir kargo firması bağlıyken kullanılır."""
    return is_enabled() or bool(current_app.config.get("CARGO_WEBHOOK_SECRET"))


def format_price(kurus):
    lira, rest = divmod(kurus, 100)
    text = f"{lira:,}".replace(",", ".")
    return f"{text},{rest:02d} TL" if rest else f"{text} TL"


def products_for(listing):
    """İhtiyacın şart koştuğu bütün özelliklere uyan ürünler; cihaz tanınmıyorsa yanlış ürün seçtirmemek için boş."""
    device = listing_device(listing)
    if device is None:
        return []
    wanted = known_values(listing, device)
    return [p for p in PRODUCTS if p.device == device.key and not any(device_specs.compare(device.key, wanted, p.specs))]


def normalize_code(value):
    """Elle yazılan kodu ('ub 7k4m9p2x' gibi) kayıtlı biçime getirir; biçime uymuyorsa None."""
    compact = re.sub(r"[\s-]+", "", value or "").upper()
    if not re.fullmatch(rf"UB[{_CODE_ALPHABET}]{{{_CODE_LENGTH}}}", compact):
        return None
    return f"UB-{compact[2:]}"


def find_shipment(code):
    normalized = normalize_code(code)
    return Shipment.query.filter_by(code=normalized).first() if normalized else None


def create_shipment(listing_id, source, item=None):
    """Gönderiyi açıp rastgele kodunu üretir (commit çağıran işleme aittir)."""
    while True:
        code = "UB-" + "".join(secrets.choice(_CODE_ALPHABET) for _ in range(_CODE_LENGTH))
        if not Shipment.query.filter_by(code=code).first():
            break
    shipment = Shipment(listing_id=listing_id, code=code, source=source, item=item[:255] if item else None)
    db.session.add(shipment)
    return shipment


def issue_missing_codes():
    """Kodlu gönderim açılmadan önce eşleşip kodsuz kalan ilanlara da kod üretir; üretilen sayıyı döndürür."""
    waiting = Listing.query.filter(
        Listing.status == 'matched', Listing.cargo_code.is_(None), ~Listing.shipment.has()
    ).all()
    for listing in waiting:
        create_shipment(listing.id, 'donor')
    try:
        db.session.commit()
    except IntegrityError:
        # Aynı anda açılan başka bir süreç kodları vermiş; ilan başına tek gönderi kuralı ikincisini engeller
        db.session.rollback()
        return 0
    return len(waiting)


def lock_shipment(listing):
    """İlanın gönderisini güncel hâliyle ve (PostgreSQL'de) satırı kilitleyerek okur; yoksa None."""
    return (
        Shipment.query.filter_by(listing_id=listing.id)
        .populate_existing()
        .with_for_update()
        .first()
    )


def _advance(shipment, allowed, **values):
    """Aşamayı yalnızca beklenen durumdan ilerletir; aynı işlem iki kez yapılamaz."""
    return bool(
        Shipment.query.filter(Shipment.id == shipment.id, Shipment.status.in_(allowed))
        .update(values, synchronize_session=False)
    )


def mark_paid(shipment, product, payment_ref=None):
    return shipment.source == 'shop' and _advance(
        shipment, ('created',), status='paid', item=product.name, price_kurus=product.price_kurus,
        payment_ref=payment_ref, paid_at=utc_now(),
    )


def mark_picked_up(shipment, announce=True):
    now = utc_now()
    updated = _advance(
        shipment, ('paid',) if shipment.source == 'shop' else ('created',), status='in_transit', picked_up_at=now
    )
    if updated:
        # Adresin en geç ne zaman silineceği bu tarihten sayılır (report_service)
        Listing.query.filter_by(id=shipment.listing_id).update({'cargo_code_at': now}, synchronize_session=False)
        if announce:
            listing = shipment.listing
            notify(listing.recipient_id, 'package_shipped', f"{listing.title}: Paketiniz yola çıktı.", listing.id)
            if shipment.source == 'shop':
                # Eşyayı firma gönderdiği için bağışçı yola çıktığını buradan öğrenir
                notify(listing.sender_id, 'package_shipped', f"{listing.title}: Aldığınız ürün yola çıktı.", listing.id)
    return updated


def mark_arrived(shipment):
    updated = _advance(shipment, ('in_transit',), status='arrived', arrived_at=utc_now())
    if updated:
        listing = shipment.listing
        notify(listing.recipient_id, 'package_arrived',
               f"{listing.title}: Paketiniz teslim edildi. Aldıysanız İlanlar sayfasından \"Teslim aldım\" deyin.", listing.id)
    return updated


# Kargo firmasının bildirebildiği olaylar
CARRIER_EVENTS = ('picked_up', 'delivered')


def apply_carrier_event(code, event, reporter):
    """
    Kargo firmasının bildirdiği olayı pakete işler (commit çağıran işleme aittir).
    'done', 'unchanged' (tekrar gelen bildirim), 'rejected' (ödenmemiş veya kapanmış) ya da 'unknown' döndürür.
    """
    shipment = find_shipment(code)
    if shipment is None:
        return 'unknown'
    listing = shipment.listing
    shipment = lock_shipment(listing)
    if shipment is None:
        return 'unknown'
    # Firmalar aynı bildirimi yeniden gönderebilir; geç gelen eski bildirim paketi geri götürmez
    already = ('arrived', 'delivered') if event == 'delivered' else ('in_transit', 'arrived', 'delivered')
    if shipment.status in already:
        return 'unchanged'
    if listing.status != 'matched':
        return 'rejected'
    # "Teslim aldık" bildirimi kaybolduysa teslimat bildirimi onu da kapsar
    if shipment.status != 'in_transit' and not mark_picked_up(shipment, announce=event == 'picked_up'):
        return 'rejected'
    if event == 'delivered' and not mark_arrived(shipment):
        return 'rejected'
    record_audit_log(
        actor_user_id=None,
        actor_role='carrier',
        action='shipment_arrived' if event == 'delivered' else 'shipment_picked_up',
        listing_id=listing.id,
        details=f"{shipment.code}: {reporter} {'teslim edildiğini' if event == 'delivered' else 'yola çıktığını'} bildirdi.",
    )
    return 'done'
