"""İlan şikâyetleri: nedenler, yöneticinin göreceği liste ve kararın ilgililere bildirilmesi."""
from sqlalchemy.orm import joinedload

from app.models.complaint import Complaint
from app.models.listing import Listing
from app.models.report import utc_iso
from app.services.notifications import notify

MAX_DETAIL = 500
OTHER = 'other'
REASONS = {
    'money': "Para isteniyor veya satış yapılıyor",
    'fake': "Sahte veya aldatıcı görünüyor",
    'unsafe': "Eşya bozuk, kirli veya tehlikeli",
    'offensive': "Uygunsuz söz veya fotoğraf var",
    'personal': "Telefon, adres gibi kişisel bilgi yazılmış",
    OTHER: "Başka bir neden",
}


def complained_listing_ids(user):
    """Üyenin daha önce şikâyet ettiği ilanlar; düğme yerine "Şikâyet ettiniz" gösterilir."""
    if user is None or user.role == 'admin':
        return set()
    return {row.listing_id for row in Complaint.query.filter_by(user_id=user.id)}


def open_complaints_by_listing():
    """Karar bekleyen şikâyetleri ilana göre toplar; en çok şikâyet edilen önce gelir."""
    rows = (
        Complaint.query.filter_by(status='open')
        .options(joinedload(Complaint.user), joinedload(Complaint.listing).joinedload(Listing.creator))
        .order_by(Complaint.id)
        .all()
    )
    grouped = {}
    for row in rows:
        listing = row.listing
        item = grouped.setdefault(row.listing_id, {
            "listing_id": listing.id,
            "title": listing.title,
            "description": listing.description,
            "listing_type": listing.listing_type,
            "status": listing.status,
            "image_url": listing.image_url,
            "creator_name": listing.creator.name,
            "creator_id": listing.created_by,
            "complaints": [],
        })
        item["complaints"].append({
            "id": row.id,
            "reason": row.reason,
            "reason_label": REASONS.get(row.reason, row.reason),
            "detail": row.detail,
            "user_name": row.user.name,
            "user_id": row.user_id,
            "created_at": utc_iso(row.created_at),
        })
    return sorted(grouped.values(), key=lambda item: -len(item["complaints"]))


def announce_removal(listing, reason=None):
    """Yönetici ilanı kaldırmadan hemen önce çağrılır: ilan sahibine, eşleşen kişiye ve şikâyet edenlere haber verir."""
    text = f"{listing.title}: İlanınız yönetici tarafından kaldırıldı."
    if reason in REASONS and reason != OTHER:
        text += f" Neden: {REASONS[reason]}."
    notify(listing.created_by, 'listing_removed', text)
    if listing.status == 'matched':
        text = f"{listing.title}: İlan yönetici tarafından kaldırıldı, eşleşme bitti."
        if listing.listing_type == 'need':
            text += " Paketi göndermeyin."
        notify(listing.matched_donor_id, 'match_ended', text)
    for complaint in Complaint.query.filter_by(listing_id=listing.id, status='open'):
        notify(complaint.user_id, 'complaint_decided',
               f"{listing.title}: Şikâyet ettiğiniz ilan kaldırıldı. Haber verdiğiniz için teşekkür ederiz.")


def dismiss(listing, complaint_ids):
    """
    Yöneticinin ekranda gördüğü şikâyetleri kapatır ve sayısını döndürür. O sırada gelen yeni şikâyet açık kalır.
    """
    rows = Complaint.query.filter(
        Complaint.listing_id == listing.id, Complaint.status == 'open', Complaint.id.in_(complaint_ids)
    ).all()
    for row in rows:
        row.status = 'dismissed'
        row.detail = None
        notify(row.user_id, 'complaint_decided',
               f"{listing.title}: Şikâyetinizi inceledik, ilanda kaldırmayı gerektiren bir durum bulmadık.", listing.id)
    return len(rows)
