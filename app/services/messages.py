"""Eşleşen bağışçı ile ihtiyaç sahibinin, telefon ve adres paylaşmadan site içinde yazışması."""
from datetime import timedelta

from sqlalchemy.exc import IntegrityError

from app import db
from app.models.listing import Listing
from app.models.message import BlockedMessage, Conversation, Message
from app.models.report import utc_iso, utc_now
from app.services import message_filter
from app.services.masking import mask_name
from app.services.notifications import notify

MAX_LENGTH = 500
RETENTION_DAYS = 30
REASONS = {
    'money': "Para istiyor",
    'contact': "Telefon veya adres istiyor",
    'offensive': "Uygunsuz veya rahatsız edici yazıyor",
    'other': "Başka bir neden",
}
# Bu kadar engellenen mesajdan sonra konuşma durur; tehdit, küfür ve cinsel içerikte ilk mesajda durur
BLOCK_LIMIT = 3
STOP_AT_ONCE = (message_filter.ABUSE, message_filter.THREAT)
BLOCK_TEXTS = {
    message_filter.PRIVATE: "Güvenliğiniz için T.C. kimlik numarası, telefon, kart, e-posta, sosyal medya hesabı, bağlantı veya açık adres yazmayın. "
                            "Adresi yalnızca yönetici görür, paket kargo koduyla gelir.",
    message_filter.MONEY: "Para, IBAN veya ücret istemek yasaktır. Eşyalar ücretsiz bağışlanır.",
    message_filter.INSULT: "Mesajınızda kırıcı bir söz var. Değiştirip yeniden gönderin.",
}
# Yöneticinin gördüğü neden
BLOCK_LABELS = {
    message_filter.PRIVATE: "Kişisel bilgi", message_filter.MONEY: "Para isteme", message_filter.INSULT: "Hakaret",
    message_filter.ABUSE: "Küfür veya cinsel içerik", message_filter.THREAT: "Tehdit",
}

# Hazır cümleler kutuya yazılır, kişi isterse değiştirip gönderir
READY_TEXTS = {
    'donor': ("Merhaba, eşyayı hazırlıyorum.", "Paketi kargoya verdim.", "Eşya hakkında sormak istediğiniz bir şey var mı?"),
    'disabled': ("Merhaba, çok teşekkür ederim.", "Eşya sorunsuz çalışıyor mu?", "Paketi ne zaman kargoya verirsiniz?"),
}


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


def lock(conversation):
    """
    Konuşmayı işlem bitene kadar başkasına kilitler ve güncel hâlini okur; gönderme, kapatma ve şikâyet sırayla işlenir.
    Değer değiştirmeyen UPDATE, satır kilidi olmayan SQLite'ta da yazma kilidini alır.
    """
    Conversation.query.filter_by(id=conversation.id).update(
        {'report_status': Conversation.report_status}, synchronize_session=False
    )
    db.session.refresh(conversation)
    return conversation


def other_person(listing, user):
    return listing.matched_donor if user.id == listing.created_by else listing.creator


def stopped_by_filter(conversation):
    """Konuşmayı kişi değil denetim durdurduysa (inceleniyor veya yönetici kapalı bıraktı) True."""
    return bool(
        conversation and conversation.reported_by_id is None and conversation.report_status in ('open', 'upheld')
    )


def closed_text(listing, conversation, user):
    """Yazılamıyorsa nedenini, yazılabiliyorsa None döndürür."""
    if listing.status != 'matched':
        return "Teslimat tamamlandı, bu konuşmaya yeni mesaj yazılamaz."
    if conversation is None or (conversation.closed_by_id is None and not _in_review_or_upheld(conversation)):
        return None
    is_reporter = conversation.reported_by_id == user.id
    if conversation.report_status == 'open':
        if stopped_by_filter(conversation):
            return "Bu konuşma güvenlik için durduruldu. Yönetici inceliyor, sonucu size bildireceğiz."
        if is_reporter:
            return "Şikâyetinizi yönetici inceliyor. Bu sırada konuşma kapalı."
    elif conversation.report_status == 'upheld' and (is_reporter or stopped_by_filter(conversation)):
        return "Yönetici bu konuşmayı kapattı, yeni mesaj yazılamaz."
    if conversation.closed_by_id == user.id and conversation.report_status != 'upheld':
        return "Bu konuşmayı kapattınız. Karşı taraf size yazamaz."
    # Şikâyet edilen kişiye şikâyet edildiği söylenmez
    return "Bu konuşma kapatıldı, yeni mesaj yazılamaz."


def _in_review_or_upheld(conversation):
    return conversation.report_status in ('open', 'upheld')


def can_reopen(listing, conversation, user):
    return bool(
        conversation and listing.status == 'matched' and conversation.closed_by_id == user.id
        and not _in_review_or_upheld(conversation)
    )


def can_report(conversation):
    """Yöneticinin kapattığı konuşma yeniden şikâyet edilemez; yoksa karşı şikâyetle karar aşılabilirdi."""
    return bool(conversation and not _in_review_or_upheld(conversation))


def check_body(listing, sender, body):
    """Mesajın engellenme nedenini, sorun yoksa None döndürür."""
    conversation = find_conversation(listing)
    earlier = [] if conversation is None else [row.body for row in Message.query.filter(
        Message.conversation_id == conversation.id, Message.sender_id == sender.id,
        Message.created_at >= utc_now() - timedelta(minutes=10),
    ).order_by(Message.id.desc()).limit(10)]
    return message_filter.check(body, earlier)


def block(listing, sender, body, kind):
    """
    Engellenen mesajı kaydeder ve kişiye söylenecek metni döndürür (commit çağıran işleme aittir).
    Gerekirse konuşmayı durdurup yöneticinin incelemesine açar.
    """
    conversation = get_or_create_conversation(listing)
    private = kind == message_filter.PRIVATE or message_filter.has_private_info(body)
    db.session.add(BlockedMessage(
        conversation_id=conversation.id, sender_id=sender.id, kind=kind, body=None if private else body
    ))
    db.session.flush()
    count = BlockedMessage.query.filter_by(conversation_id=conversation.id, sender_id=sender.id).count()
    if kind not in STOP_AT_ONCE and count < BLOCK_LIMIT:
        warning = " Bir kez daha olursa konuşma durur ve yönetici inceler." if count == BLOCK_LIMIT - 1 else ""
        return f"Mesaj gönderilmedi. {BLOCK_TEXTS[kind]}{warning}"
    conversation.report_status, conversation.report_reason = 'open', kind
    conversation.reported_by_id = None
    notify(other_person(listing, sender).id, 'conversation_update',
           f"{listing.title}: Konuşmanız güvenlik için durduruldu. Yönetici inceliyor. Sizin bir şey yapmanız gerekmiyor.", listing.id)
    return "Mesaj gönderilmedi. Konuşma durduruldu, yönetici inceleyecek."


def blocked_sender(conversation):
    """Denetimin durdurduğu konuşmada son engellenen mesajın sahibi."""
    row = BlockedMessage.query.filter_by(conversation_id=conversation.id).order_by(BlockedMessage.id.desc()).first()
    return row.sender_id if row else None


def messages_for_review(conversation):
    """Yönetici için gönderilen ve engellenen mesajlar, yazılma sırasıyla."""
    names = {conversation.creator_id: conversation.creator.name, conversation.partner_id: conversation.partner.name}
    rows = [(m.created_at, 0, m.id, {"sender": names[m.sender_id], "body": m.body, "blocked": None})
            for m in Message.query.filter_by(conversation_id=conversation.id)]
    rows += [(m.created_at, 1, m.id, {
        "sender": names[m.sender_id], "blocked": BLOCK_LABELS[m.kind],
        "body": m.body or "Kişisel bilgi içerdiği için metin saklanmadı.",
    }) for m in BlockedMessage.query.filter_by(conversation_id=conversation.id)]
    return [{**row[3], "created_at": utc_iso(row[0])} for row in sorted(rows, key=lambda row: row[:3])]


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
               f"{listing.title}: Yeni bir mesajınız var. Mesajlar sayfasından okuyun.", listing.id)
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
    """Konuşmayı inceleme bitene kadar durdurur. Kimin kapattığı değişmez; açma hakkı şikâyet edene geçmez."""
    conversation.report_status = 'open'
    conversation.report_reason = reason
    conversation.reported_by_id = user.id


def decide_report(conversation, reopen):
    """
    Kararı ilgililere bildirir. Engellenen mesajlar karardan sonra gerekmediği için silinir.
    Kişinin kendi kapattığı konuşmayı yönetici açmaz; onu yalnızca kapatan açabilir.
    """
    title = conversation.listing.title
    still_closed = conversation.closed_by_id is not None
    BlockedMessage.query.filter_by(conversation_id=conversation.id).delete(synchronize_session='fetch')
    if stopped_by_filter(conversation):
        conversation.report_status = 'dismissed' if reopen else 'upheld'
        text = "kapatıldı. Kargo işlemleriniz bundan etkilenmez."
        if reopen:
            text = "taraflardan biri kapattığı için kapalı kalıyor." if still_closed else "yeniden açıldı, yazışabilirsiniz."
        for user_id in (conversation.creator_id, conversation.partner_id):
            notify(user_id, 'conversation_update', f"{title}: Yönetici konuşmanızı inceledi. Konuşma {text}",
                   conversation.listing_id)
        return
    if reopen:
        conversation.report_status = 'dismissed'
        text = "Şikâyetinizi inceledik, sorun bulmadık. " + (
            "Konuşma kapatılmış olduğu için kapalı kalıyor." if still_closed
            else "Konuşma yeniden açıldı; isterseniz kendiniz kapatabilirsiniz."
        )
    else:
        conversation.report_status = 'upheld'
        text = "Şikâyetinizi inceledik, konuşma kapalı kalacak. Haber verdiğiniz için teşekkür ederiz."
    notify(conversation.reported_by_id, 'complaint_decided', f"{title}: {text}", conversation.listing_id)


def _delete(conversation_ids):
    if conversation_ids:
        BlockedMessage.query.filter(BlockedMessage.conversation_id.in_(conversation_ids)).delete(synchronize_session='fetch')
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
    removed += BlockedMessage.query.filter(
        BlockedMessage.created_at <= limit, BlockedMessage.conversation_id.notin_(kept)
    ).delete(synchronize_session=False)
    # Eşleşme sürüyorsa kapatılmış konuşma kapalı kalmalı; bu yüzden yalnızca bitenler kaldırılır
    Conversation.query.filter(
        Conversation.created_at <= limit,
        Conversation.report_status != 'open',
        Conversation.id.notin_(db.select(Message.conversation_id)),
        Conversation.id.notin_(db.select(BlockedMessage.conversation_id)),
        Conversation.listing_id.notin_(db.select(Listing.id).where(Listing.status == 'matched')),
    ).delete(synchronize_session=False)
    return removed
