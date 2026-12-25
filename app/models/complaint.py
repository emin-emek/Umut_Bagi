from app import db
from app.models.report import utc_now


class Complaint(db.Model):
    """Bir üyenin bir ilan hakkındaki şikâyeti. Kimin şikâyet ettiğini yalnızca yönetici görür."""

    __tablename__ = 'complaints'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    listing_id = db.Column(db.Integer, db.ForeignKey('listings.id', ondelete='CASCADE'), nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    reason = db.Column(db.String(20), nullable=False)
    # Serbest metin kişisel bilgi içerebilir; yönetici karar verince silinir
    detail = db.Column(db.String(500), nullable=True)
    # İlan kaldırılırsa şikâyet de silinir; bu yüzden tek kapanış hâli "sorun bulunmadı"dır
    status = db.Column(db.String(10), default='open', nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    __table_args__ = (
        # Kişi aynı ilanı bir kez şikâyet edebilir
        db.UniqueConstraint('listing_id', 'user_id', name='uq_complaint_listing_user'),
        db.CheckConstraint("status IN ('open', 'dismissed')", name='check_complaint_status'),
    )

    listing = db.relationship('Listing')
    user = db.relationship('User')
