"""Kişiye haber verme: her olay sitede görünür, kişi istiyorsa ve numarası doğrulanmışsa SMS olarak da gider."""
from datetime import timedelta

from flask import current_app

from app import db
from app.models.notification import Notification
from app.models.report import utc_now
from app.models.user import User
from app.services import sms

RETENTION_DAYS = 90

# Telefonu başkası da görebilir: SMS'te eşyanın adı, sağlık veya engel bilgisi, adres ve kişi adı yazmaz
SMS_TEXTS = {
    'application_decided': "Başvurunuz sonuçlandı. Sonucu hesabınızda görebilirsiniz.",
    'donation_offered': "Size uygun olabilecek bir ilan var. Bir süre sizin için ayırdık, hesabınızdan cevaplayın.",
    'need_claimed': "İlanınıza karşılık veren biri var. Ayrıntılar hesabınızda.",
    'donation_requested': "İlanınız talep edildi. Ne yapacağınızı hesabınızda görebilirsiniz.",
    'cargo_code_ready': "Kargo kodunuz hazır. Kodu hesabınızda görebilirsiniz.",
    'package_shipped': "Paketiniz yola çıktı.",
    'package_arrived': "Paketiniz teslim edildi. Aldıysanız hesabınızdan onaylayın.",
    'package_received': "Gönderdiğiniz paket alıcısına ulaştı. Teşekkür ederiz.",
    'match_ended': "İlanınızda bir değişiklik oldu. Ayrıntılar hesabınızda.",
    'listing_removed': "İlanınız hakkında bir karar verildi. Ayrıntılar hesabınızda.",
    'message_received': "Yeni bir mesajınız var. Hesabınızdan okuyabilirsiniz.",
    'conversation_update': "Bir konuşmanızla ilgili haber var. Ayrıntılar hesabınızda.",
    'phone_released': "Hesabınızdaki telefon numarasını kontrol edin.",
    'complaint_decided': "Bildiriminiz incelendi. Sonucu hesabınızda görebilirsiniz.",
}


def sms_text(kind):
    return f"Umut Bağı: {SMS_TEXTS[kind]}"


def can_receive_sms(user):
    """Doğrulanmamış numara başkasının olabilir; ona mesaj gönderilmez."""
    return bool(user.sms_enabled and user.phone_verified_at and (user.login_phone or user.phone))


def notify(user_id, kind, text, listing_id=None):
    """Bildirimi ekler (commit çağıran işleme aittir); işlem geri alınırsa bildirim de SMS de oluşmaz."""
    if kind not in SMS_TEXTS:
        raise ValueError(f"Bilinmeyen bildirim: {kind}")
    user = db.session.get(User, user_id) if user_id else None
    if user is None or user.role == 'admin':
        return None
    status = 'none'
    if can_receive_sms(user):
        status = {'real': 'pending', 'demo': 'preview'}.get(sms.mode(), 'none')
    notification = Notification(
        user_id=user.id, kind=kind, text=text[:500], sms_status=status, listing_id=listing_id
    )
    db.session.add(notification)
    return notification


def notify_match_ended(listing, reason, except_user_id=None):
    """Eşleşme bozulmadan hemen önce çağrılır; kararı veren dışındaki tarafa haber verir."""
    for user_id in {listing.created_by, listing.matched_donor_id} - {except_user_id, None}:
        notify(user_id, 'match_ended', f"{listing.title}: {reason}", listing.id)


def unread_count(user_id):
    return Notification.query.filter_by(user_id=user_id, read_at=None).count()


def purge_old_notifications(now):
    return Notification.query.filter(Notification.created_at <= now - timedelta(days=RETENTION_DAYS)).delete(
        synchronize_session=False
    )


def send_pending_sms(now=None, limit=100):
    """Bekleyen SMS'leri gönderir ve gönderilen sayıyı döndürür. `flask send-sms` düzenli çağırır."""
    now = now or utc_now()
    if sms.mode() != 'real':
        return 0
    # Bir günden eski haber artık yanıltıcı olabilir; sitede görünmeye devam eder
    Notification.query.filter(
        Notification.sms_status == 'pending', Notification.created_at < now - timedelta(days=1)
    ).update({'sms_status': 'none'}, synchronize_session=False)
    db.session.commit()
    if not sms.is_daytime(now):
        return 0
    waiting = [row.id for row in db.session.query(Notification.id).filter_by(sms_status='pending')
               .order_by(Notification.id).limit(limit)]
    if not waiting:
        return 0
    try:
        token = sms.login()
    except sms.SmsError as exc:
        current_app.logger.warning("SMS servisine girilemedi, sonra denenecek: %s", exc)
        return 0
    sent = 0
    for notification_id in waiting:
        # Önce sahiplenilir: iki süreç aynı mesajı gönderemez, yarıda kesilen mesaj da ikinci kez gitmez
        claimed = Notification.query.filter_by(id=notification_id, sms_status='pending').update(
            {'sms_status': 'sending'}, synchronize_session=False
        )
        db.session.commit()
        if not claimed:
            continue
        notification = db.session.get(Notification, notification_id, populate_existing=True)
        user = db.session.get(User, notification.user_id, populate_existing=True)
        if not can_receive_sms(user):
            notification.sms_status = 'none'  # Bu arada kapattı veya numarasını değiştirdi
        else:
            try:
                sms.send(token, user.login_phone or user.phone, sms_text(notification.kind))
                notification.sms_status = 'sent'
                sent += 1
            except sms.SmsError as exc:
                current_app.logger.warning("SMS gönderilemedi (bildirim #%s): %s", notification_id, exc)
                notification.sms_status = 'failed'
        db.session.commit()
    return sent
