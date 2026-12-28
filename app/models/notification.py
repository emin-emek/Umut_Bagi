from app import db
from app.models.report import utc_now


class Notification(db.Model):
    """
    Kişiye gösterilen bildirim. Sitedeki metin ilanın adını içerebilir; SMS metni içermez (services/notifications.py).
    """

    __tablename__ = 'notifications'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    kind = db.Column(db.String(32), nullable=False)
    text = db.Column(db.String(500), nullable=False)
    # Bildirimin ilgili olduğu ilan; tıklayınca doğru sayfa açılır. Eski bildirimlerde boştur
    listing_id = db.Column(db.Integer, db.ForeignKey('listings.id', ondelete='SET NULL'), nullable=True)
    # none: gönderilmeyecek, preview: deneme, pending -> sending -> sent veya failed: gerçek servis
    sms_status = db.Column(db.String(10), default='none', nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False, index=True)
    read_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.CheckConstraint(
            "sms_status IN ('none', 'preview', 'pending', 'sending', 'sent', 'failed')", name="check_sms_status"
        ),
    )
