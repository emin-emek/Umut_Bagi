"""Eşleşen bağışçı ile ihtiyaç sahibinin, telefon ve adres paylaşmadan site içinde yazışması."""
import re
from datetime import timedelta

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.listing import Listing
from app.models.message import Conversation, Message
from app.models.report import utc_iso, utc_now
from app.services.masking import mask_name
from app.services.matching import _fold
from app.services.notifications import notify
from app.services.phone import normalize_mobile
from app.services.voice_assistant import normalize_spoken_phone

MAX_LENGTH = 500
RETENTION_DAYS = 30
REASONS = {
    'money': "Para istiyor",
    'contact': "Telefon veya adres istiyor",
    'offensive': "Uygunsuz veya rahatsız edici yazıyor",
    'other': "Başka bir neden",
}
CONTACT_ERROR = (
    "Mesaj gönderilmedi. Güvenliğiniz için telefon, e-posta, bağlantı veya açık adres yazmayın. "
    "Adresi yalnızca yönetici görür, paket kargo koduyla gelir."
)

# Hazır cümleler kutuya yazılır, kişi isterse değiştirip gönderir
READY_TEXTS = {
    'donor': ("Merhaba, eşyayı hazırlıyorum.", "Paketi kargoya verdim.", "Eşya hakkında sormak istediğiniz bir şey var mı?"),
    'disabled': ("Merhaba, çok teşekkür ederim.", "Eşya sorunsuz çalışıyor mu?", "Paketi ne zaman kargoya verirsiniz?"),
}

# Telefon, T.C. kimlik, IBAN ve kart numaraları: araya boşluk veya işaret konsa da uzun rakam dizisi
_LONG_NUMBER = re.compile(r"(?:\d[\s().,/_\-]*){10,}")
_EMAIL_OR_LINK = re.compile(
    r"@|https?:|www\.|\b[\w-]+\.(?:com|net|org|tr|me|io)\b|\b(?:gmail|hotmail|outlook|icloud|yahoo)\b"
)
_STREET = re.compile(r"\b(?:mah|mahalle\w*|sok|sk|sokak\w*|sokag\w*|cad|cd|cadde\w*|bulvar\w*|apt|apartman\w*|site\w*)\b")
_DOOR = re.compile(r"\b(?:no|numara\w*|daire|kat|kapi)\b[\s:.]*\d")


def has_contact_info(text):
    """Mesajda iletişim bilgisi olup olmadığına bakar. Her yazımı yakalayamaz; asıl koruma uyarı ve şikâyettir."""
    folded = _fold(text)
    return bool(
        _LONG_NUMBER.search(folded)
        or _EMAIL_OR_LINK.search(folded)
        or (_STREET.search(folded) and _DOOR.search(folded))
        or normalize_mobile(normalize_spoken_phone(text) or "")
    )


def can_read(listing, user):
    """Yalnızca şu an eşleşmiş veya teslimatı tamamlamış iki kişi."""
    return (
        listing is not None
        and listing.status in ('matched', 'closed')
        and listing.matched_donor_id is not None
        and user.id in (listing.created_by, listing.matched_donor_id)
    )


def find_conversation(listing):
    return Conversation.query.filter_by(
        listing_id=listing.id, creator_id=listing.created_by, partner_id=listing.matched_donor_id
    ).first()


def get_or_create_conversation(listing):
    conversation = find_conversation(listing)
    if conversation is None:
        conversation = Conversation(
            listing_id=listing.id, creator_id=listing.created_by, partner_id=listing.matched_donor_id
        )
        try:
            with db.session.begin_nested():
                db.session.add(conversation)
        except IntegrityError:
            conversation = find_conversation(listing)  # İki taraf aynı anda ilk mesajı yazdı
    return conversation


def other_person(listing, user):
    return listing.matched_donor if user.id == listing.created_by else listing.creator


def closed_text(listing, conversation, user):
    """Yazılamıyorsa nedenini, yazılabiliyorsa None döndürür."""
    if listing.status != 'matched':
        return "Teslimat tamamlandı, bu konuşmaya yeni mesaj yazılamaz."
    if conversation is None or conversation.closed_by_id is None:
        return None
    if conversation.report_status == 'open' and conversation.reported_by_id == user.id:
        return "Şikâyetinizi yönetici inceliyor. Bu sırada konuşma kapalı."
    if conversation.closed_by_id == user.id:
        return "Bu konuşmayı kapattınız. Karşı taraf size yazamaz."
    return "Bu konuşma kapatıldı, yeni mesaj yazılamaz."


def can_reopen(listing, conversation, user):
    return bool(
        conversation and listing.status == 'matched' and conversation.closed_by_id == user.id
        and conversation.report_status != 'open'
    )


def send(listing, sender, body):
    """Mesajı ekler (commit çağıran işleme aittir). Okunmamış mesajı varken karşı tarafa yeniden bildirim gitmez."""
    conversation = get_or_create_conversation(listing)
    already_told = Message.query.filter_by(
        conversation_id=conversation.id, sender_id=sender.id, read_at=None
    ).first() is not None
    message = Message(conversation_id=conversation.id, sender_id=sender.id, body=body)
    db.session.add(message)
    if not already_told:
        notify(other_person(listing, sender).id, 'message_received',
               f"{listing.title}: Yeni bir mesajınız var. Mesajlar sayfasından okuyun.")
    return message


def mark_read(conversation, user):
    return Message.query.filter(
        Message.conversation_id == conversation.id, Message.sender_id != user.id, Message.read_at.is_(None)
    ).update({'read_at': utc_now()}, synchronize_session=False)


def serialize(message, viewer_id):
    """Gönderenin kimliği gitmez; yalnızca mesajın bakan kişiye ait olup olmadığı bildirilir."""
    return {
        "id": message.id, "mine": message.sender_id == viewer_id, "body": message.body,
        "created_at": utc_iso(message.created_at),
    }


def _unread(user):
    return Message.query.join(Conversation).join(Listing, Listing.id == Conversation.listing_id).filter(
        Message.sender_id != user.id,
        Message.read_at.is_(None),
        db.or_(Conversation.creator_id == user.id, Conversation.partner_id == user.id),
        # Bozulan eşleşmenin konuşması artık açılamaz, sayılmaz
        Listing.status.in_(('matched', 'closed')),
        Listing.created_by == Conversation.creator_id,
        Listing.matched_donor_id == Conversation.partner_id,
    )


def unread_count(user):
    return _unread(user).count()


def conversation_rows(user):
    """Kişinin yazışabileceği eşleşmeler ve biten konuşmaları; son yazışılan önce."""
    listings = Listing.query.filter(
        Listing.status.in_(('matched', 'closed')),
        Listing.matched_donor_id.isnot(None),
        db.or_(Listing.created_by == user.id, Listing.matched_donor_id == user.id),
    ).all()
    unread = {row.conversation_id for row in _unread(user)}
    rows = []
    for listing in listings:
        conversation = find_conversation(listing)
        last = (
            Message.query.filter_by(conversation_id=conversation.id).order_by(Message.id.desc()).first()
            if conversation else None
        )
        if last is None and listing.status != 'matched':
            continue
        rows.append({
            "listing_id": listing.id,
            "title": listing.title,
            "person": mask_name(other_person(listing, user).name),
            "last": last.body if last else None,
            "mine": bool(last and last.sender_id == user.id),
            "at": utc_iso(last.created_at) if last else None,
            "is_new": bool(conversation and conversation.id in unread),
            "order": last.id if last else 0,
        })
    return sorted(rows, key=lambda row: -row["order"])


def report(conversation, user, reason):
    """Konuşmayı hemen kapatır ve yöneticinin incelemesine açar."""
    conversation.report_status = 'open'
    conversation.report_reason = reason
    conversation.reported_by_id = conversation.closed_by_id = user.id


def decide_report(conversation, reopen):
    title = conversation.listing.title
    if reopen:
        conversation.report_status, conversation.closed_by_id = 'dismissed', None
        text = "Şikâyetinizi inceledik, sorun bulmadık. Konuşma yeniden açıldı; isterseniz kendiniz kapatabilirsiniz."
    else:
        conversation.report_status = 'upheld'
        text = "Şikâyetinizi inceledik, konuşma kapalı kalacak. Haber verdiğiniz için teşekkür ederiz."
    notify(conversation.reported_by_id, 'complaint_decided', f"{title}: {text}")


def _delete(conversation_ids):
    if conversation_ids:
        Message.query.filter(Message.conversation_id.in_(conversation_ids)).delete(synchronize_session='fetch')
        Conversation.query.filter(Conversation.id.in_(conversation_ids)).delete(synchronize_session='fetch')


def delete_for_listings(listing_ids):
    _delete([row.id for row in Conversation.query.filter(Conversation.listing_id.in_(listing_ids))])


def delete_for_user(user_id):
    _delete([row.id for row in Conversation.query.filter(
        db.or_(Conversation.creator_id == user_id, Conversation.partner_id == user_id)
    )])


def purge_old_messages(now):
    """30 günü geçen mesajları siler; incelenen şikâyetin konuşması karar verilene kadar kalır."""
    limit = now - timedelta(days=RETENTION_DAYS)
    kept = db.select(Conversation.id).where(Conversation.report_status == 'open')
    removed = Message.query.filter(
        Message.created_at <= limit, Message.conversation_id.notin_(kept)
    ).delete(synchronize_session=False)
    # Eşleşme sürüyorsa kapatılmış konuşma kapalı kalmalı; bu yüzden yalnızca bitenler kaldırılır
    Conversation.query.filter(
        Conversation.created_at <= limit,
        Conversation.report_status != 'open',
        Conversation.id.notin_(db.select(Message.conversation_id)),
        Conversation.listing_id.notin_(db.select(Listing.id).where(Listing.status == 'matched')),
    ).delete(synchronize_session=False)
    return removed
