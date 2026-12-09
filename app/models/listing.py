from app import db


class Listing(db.Model):
    """
    Umut Bağı platformundaki ilanları/ihtiyaçları temsil eden model.
    Durumlar: 'open' (Açık), 'matched' (Eşleşti/Üstlenildi), 'closed' (Kapatıldı).
    Onay Durumları: 'pending_verification', 'approved', 'rejected', 'insufficient_document'.
    """

    __tablename__ = 'listings'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    title = db.Column(db.String(255), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(100), nullable=False)
    status = db.Column(db.String(50), default='open', nullable=False)
    approval_status = db.Column(db.String(50), default='pending_verification', nullable=False)
    rejection_reason = db.Column(db.String(500), nullable=True)
    listing_type = db.Column(db.String(50), default='donation', nullable=False)  # 'donation' veya 'need'
    city = db.Column(db.String(100), nullable=True)
    district = db.Column(db.String(100), nullable=True)
    image_url = db.Column(db.String(255), nullable=True)
    # İlanı Talep Eden (Eşleşen) Kullanıcının Girdiği İletişim Bilgileri
    claimer_name = db.Column(db.String(150), nullable=True)
    claimer_phone = db.Column(db.String(20), nullable=True)
    claimer_address = db.Column(db.Text, nullable=True)

    # İhtiyaç İlanını Açan Kişinin İletişim Bilgileri
    contact_phone = db.Column(db.String(20), nullable=True)
    contact_address = db.Column(db.Text, nullable=True)

    # Yabancı Anahtarlar (Foreign Keys)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    matched_donor_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)

    # İlan durumu ve onay durumu denetimi
    __table_args__ = (
        db.CheckConstraint("status IN ('open', 'matched', 'closed')", name="check_listing_status"),
        db.CheckConstraint(
            "approval_status IN ('pending_verification', 'approved', 'rejected', 'insufficient_document')",
            name="check_listing_approval_status",
        ),
    )

    # İlişkiler
    creator = db.relationship(
        'User',
        foreign_keys=[created_by],
        back_populates='created_listings',
    )

    matched_donor = db.relationship(
        'User',
        foreign_keys=[matched_donor_id],
        back_populates='matched_listings',
    )

    reports = db.relationship(
        'HealthReport',
        back_populates='listing',
        lazy=True,
    )

    def to_dict(self, include_contact=False, include_moderation=False):
        """Model verilerini sözlük biçimine dönüştürür."""
        data = {
            "id": self.id,
            "title": self.title,
            "description": self.description,
            "category": self.category,
            "status": self.status,
            "approval_status": self.approval_status,
            "listing_type": self.listing_type,
            "city": self.city,
            "district": self.district,
            "image_url": self.image_url,
            "created_by": self.created_by,
            "matched_donor_id": self.matched_donor_id,
        }
        if include_moderation:
            data["rejection_reason"] = self.rejection_reason
        if include_contact:
            data.update({
                "claimer_name": self.claimer_name,
                "claimer_phone": self.claimer_phone,
                "claimer_address": self.claimer_address,
                "contact_phone": self.contact_phone,
                "contact_address": self.contact_address,
            })
        return data

    def __repr__(self):
        return f"<Listing {self.title} ({self.status} / {self.approval_status})>"
