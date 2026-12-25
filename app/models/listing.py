import json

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
    created_by = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    # Bağışçının ihtiyacı üstlendiği an
    match_confirmed_at = db.Column(db.DateTime, nullable=True)
    # Üstlenmenin veya talebin yapıldığı an; gönderilmeyen üstlenmeler buna göre düşer
    match_requested_at = db.Column(db.DateTime, nullable=True)
    # Reddedilen bağışçılar aynı ilana yeniden teklif gönderemez (virgülle ayrılmış kimlikler)
    declined_donor_ids = db.Column(db.Text, nullable=True)

    # İhtiyaç, eşleşen bir bağış ilanıyla karşılanıyorsa o ilan; doluyken yeni teklif alınmaz ve ilan listede görünmez
    fulfilled_by_id = db.Column(db.Integer, db.ForeignKey('listings.id', ondelete='SET NULL'), nullable=True, index=True)
    # Kişinin "Hayır" dediği bağış önerileri (virgülle ayrılmış ilan kimlikleri)
    dismissed_donation_ids = db.Column(db.Text, nullable=True)
    # Bağışın sırayla sorulduğu ihtiyaç ilanları (virgülle ayrılmış, sonuncusu şu an sorulan) ve son sorunun zamanı
    offered_need_ids = db.Column(db.Text, nullable=True)
    offered_at = db.Column(db.DateTime, nullable=True)
    # Seçilen cihaz türü ve sorulara verilen cevaplar (JSON); sorular app/services/device_specs.py içindedir
    device = db.Column(db.String(40), nullable=True)
    specs = db.Column(db.Text, nullable=True)
    # Bağışlanan ürünün etiketinde yazan taşıma sınırı
    max_weight_kg = db.Column(db.Integer, nullable=True)

    # Tek teslim şekli kargodur: adresi yalnızca yönetici ve kargo firması görür, bağışçı gönderi kodunu alır.
    # 'hand' (elden teslim) alıcının telefon ve adresini bağışçıya açtığı için kaldırıldı; eski kayıtlar çevrilir.
    delivery_method = db.Column(db.String(10), default='cargo', nullable=False)
    cargo_company = db.Column(db.String(60), nullable=True)
    cargo_code = db.Column(db.String(64), nullable=True)
    cargo_code_at = db.Column(db.DateTime, nullable=True)

    matched_donor_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)

    # İlan durumu ve onay durumu denetimi
    __table_args__ = (
        db.Index("ix_listings_status_type", "status", "listing_type"),
        db.CheckConstraint("status IN ('open', 'matched', 'closed')", name="check_listing_status"),
        db.CheckConstraint("delivery_method IN ('cargo', 'hand')", name="check_listing_delivery_method"),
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

    # Alıcısı gizli paketi (kod ve aşaması)
    shipment = db.relationship(
        'Shipment',
        back_populates='listing',
        uselist=False,
        cascade='all, delete-orphan',
    )

    @property
    def spec_values(self):
        """Cihaz sorularına verilen cevaplar."""
        return json.loads(self.specs) if self.specs else {}

    @property
    def needs_cargo_code(self):
        return self.status == 'matched' and not self.cargo_code and self.shipment is None

    @property
    def recipient_id(self):
        """Eşyayı alacak engelli bireyin kimliği."""
        return self.created_by if self.listing_type == 'need' else self.matched_donor_id

    @property
    def sender_id(self):
        """Eşyayı gönderecek bağışçının kimliği."""
        return self.matched_donor_id if self.listing_type == 'need' else self.created_by

    def recipient_contact(self):
        """Eşyayı alacak kişinin teslimat bilgileri."""
        if self.listing_type == 'need':
            name = self.creator.name if self.creator else None
            return {"name": name, "phone": self.contact_phone, "address": self.contact_address}
        return {"name": self.claimer_name, "phone": self.claimer_phone, "address": self.claimer_address}

    def erase_contact(self):
        """Teslimat bittiğinde telefon ve adresi ilandan siler."""
        self.contact_phone = None
        self.contact_address = None
        self.claimer_name = None
        self.claimer_phone = None
        self.claimer_address = None

    def close_delivery(self):
        """Teslimatı tamamlar; bağlı ihtiyaç ilanlarıyla birlikte kapatıp iletişim bilgilerini siler."""
        if self.shipment is not None:
            self.shipment.status = 'delivered'
        for listing in (self, *self.linked_needs()):
            listing.status = 'closed'
            listing.erase_contact()

    def has_declined(self, user_id):
        return str(user_id) in (self.declined_donor_ids or '').split(',')

    def has_dismissed(self, donation_id):
        return str(donation_id) in (self.dismissed_donation_ids or '').split(',')

    def dismiss_donation(self, donation_id):
        """Bu bağışın ihtiyaç sahibine bir daha sorulmamasını sağlar."""
        if not self.has_dismissed(donation_id):
            self.dismissed_donation_ids = ','.join(filter(None, [self.dismissed_donation_ids, str(donation_id)]))

    @property
    def offer_history(self):
        return [int(item) for item in (self.offered_need_ids or '').split(',') if item]

    def linked_needs(self):
        """Bu bağışla karşılanan ihtiyaç ilanları."""
        return Listing.query.filter_by(fulfilled_by_id=self.id).all()

    def clear_match(self):
        """Eşleşmeyi kaldırır, talep edenin kişisel verilerini siler ve ilanı yeniden açar."""
        # Bağış gerçekleşmedi: beklemeye alınan ihtiyaç ilanı yeniden yayınlanır
        for need in self.linked_needs():
            need.fulfilled_by_id = None
        self.status = 'open'
        self.offered_need_ids = None
        self.offered_at = None
        self.matched_donor_id = None
        self.match_confirmed_at = None
        self.match_requested_at = None
        self.delivery_method = 'cargo'
        self.cargo_company = None
        self.cargo_code = None
        self.cargo_code_at = None
        self.shipment = None
        self.claimer_name = None
        self.claimer_phone = None
        self.claimer_address = None

    def to_dict(self, include_contact=False, include_claimer=False, include_moderation=False):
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
            "max_weight_kg": self.max_weight_kg,
        }
        if include_moderation:
            data["rejection_reason"] = self.rejection_reason
        # İlanı açanın bilgileri
        if include_contact:
            data.update({
                "contact_phone": self.contact_phone,
                "contact_address": self.contact_address,
            })
        # Bağışı talep edenin bilgileri
        if include_claimer:
            data.update({
                "claimer_name": self.claimer_name,
                "claimer_phone": self.claimer_phone,
                "claimer_address": self.claimer_address,
            })
        return data

    def __repr__(self):
        return f"<Listing {self.title} ({self.status} / {self.approval_status})>"
