from app import db
from app.models.report import utc_now


class Shipment(db.Model):
    """
    Alıcısı gizli paket. Gönderen yalnızca `code` değerini bilir; adres burada tutulmaz,
    yetkili yönetici paketi bu koddan bulup ilandaki adresi kayda geçerek açar.
    """

    __tablename__ = 'shipments'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    listing_id = db.Column(
        db.Integer, db.ForeignKey('listings.id', ondelete='CASCADE'), unique=True, nullable=False
    )
    code = db.Column(db.String(16), unique=True, nullable=False)
    # 'donor': bağışçı elindeki eşyayı gönderir; 'shop': bağışçı öder, firma gönderir
    source = db.Column(db.String(10), nullable=False)
    # created -> (shop ise) paid -> in_transit -> arrived (kargo teslim etti) -> delivered (alıcı onayladı)
    status = db.Column(db.String(12), default='created', nullable=False)
    # Alınan ürünün adı veya bağışçının elindeki eşya için yazdığı özellikler
    item = db.Column(db.String(255), nullable=True)
    price_kurus = db.Column(db.Integer, nullable=True)
    # Paycell test ortamının verdiği işlem numarası; örnek ekranla ödendiyse boştur
    payment_ref = db.Column(db.String(64), nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    paid_at = db.Column(db.DateTime, nullable=True)
    picked_up_at = db.Column(db.DateTime, nullable=True)
    arrived_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.CheckConstraint("source IN ('donor', 'shop')", name="check_shipment_source"),
        db.CheckConstraint(
            "status IN ('created', 'paid', 'in_transit', 'arrived', 'delivered')", name="check_shipment_status"
        ),
    )

    listing = db.relationship('Listing', back_populates='shipment')

    @property
    def is_in_progress(self):
        """Parası ödenmiş veya kargoya verilmiş; artık vazgeçilemez."""
        return self.status in ('paid', 'in_transit', 'arrived')

    @property
    def opens_address(self):
        """Yönetici bu paket için alıcının adresini şu an açabilir mi?"""
        return self.status == 'in_transit' or self.status == ('paid' if self.source == 'shop' else 'created')

    def __repr__(self):
        return f"<Shipment {self.code} ({self.source}, {self.status})>"
