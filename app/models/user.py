from werkzeug.security import check_password_hash, generate_password_hash
from app import db
from app.models.report import turkey_date, utc_iso

class User(db.Model):
    """
    Umut Bağı platformundaki kullanıcıları temsil eden model.
    Roller: 'disabled' (Engelli birey), 'donor' (Destekçi/Bağışçı) veya 'admin' (Vakıf yöneticisi).
    """
    __tablename__ = 'users'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    name = db.Column(db.String(255), nullable=False)
    # Kişi hesabına telefonuyla girer; e-posta isteğe bağlıdır (yönetici hesapları e-postayla açılır)
    login_phone = db.Column(db.String(20), unique=True, nullable=True)
    # Numaranın kişiye ait olduğu Hızlı Giriş ile doğrulandıysa zamanı; elle yazılan numarada boştur
    phone_verified_at = db.Column(db.DateTime, nullable=True)
    # Kişi SMS bildirimlerini kapatabilir; sitedeki bildirimler her durumda görünür
    sms_enabled = db.Column(db.Boolean, default=True, server_default=db.true(), nullable=False)
    email = db.Column(db.String(255), unique=True, nullable=True)
    password_hash = db.Column(db.String(255), nullable=True)
    role = db.Column(db.String(50), nullable=False)
    is_verified = db.Column(db.Boolean, default=False, nullable=False)
    disability_summary = db.Column(db.Text, nullable=True)
    disability_percentage = db.Column(db.Integer, nullable=True)
    disability_group = db.Column(db.String(100), nullable=True)
    tc_hash = db.Column(db.String(64), unique=True, nullable=True)
    report_expiry_date = db.Column(db.Date, nullable=True)
    phone = db.Column(db.String(20), nullable=True)
    address = db.Column(db.Text, nullable=True)

    # Yönetici hesapları için iki adımlı giriş (TOTP)
    totp_secret_encrypted = db.Column(db.Text, nullable=True)
    totp_confirmed_at = db.Column(db.DateTime, nullable=True)
    totp_last_step = db.Column(db.Integer, nullable=True)

    # Belge tanıma, tutarlılık kontrolü ve resmî inceleme durumları (birbirinden bağımsız)
    identity_document_status = db.Column(db.String(32), default='not_submitted', nullable=False)
    disability_report_status = db.Column(db.String(32), default='not_submitted', nullable=False)
    document_classification_status = db.Column(db.String(32), default='pending', nullable=False)
    document_consistency_status = db.Column(db.String(32), default='pending', nullable=False)
    verification_submitted_at = db.Column(db.DateTime, nullable=True)
    verification_reviewed_at = db.Column(db.DateTime, nullable=True)
    verification_reviewer_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    donation_eligibility_status = db.Column(db.String(32), default='not_eligible', nullable=False)

    # Rollerin geçerliliğini veri tabanı düzeyinde denetlemek için Check Constraint ekliyoruz
    __table_args__ = (
        db.CheckConstraint("role IN ('disabled', 'donor', 'admin')", name="check_user_role"),
    )

    # İlişkiler:
    # 1. Kullanıcının oluşturduğu ilanlar (Örn: Engelli bireyin açtığı ihtiyaç ilanları)
    created_listings = db.relationship(
        'Listing',
        foreign_keys='Listing.created_by',
        back_populates='creator',
        cascade='all, delete-orphan',
        lazy=True
    )

    # 2. Donörün eşleştiği/üstlendiği ilanlar (Örn: Donörün yardım etmek için üstlendiği ilanlar)
    matched_listings = db.relationship(
        'Listing',
        foreign_keys='Listing.matched_donor_id',
        back_populates='matched_donor',
        lazy=True
    )

    @property
    def has_current_verification(self):
        """Yönetici onayı var ve süreli raporun geçerlilik tarihi geçmemiş."""
        return bool(self.is_verified) and (
            self.report_expiry_date is None or self.report_expiry_date >= turkey_date()
        )

    def set_password(self, password):
        """Parolayı güvenli bir biçimde hash'leyerek saklar."""
        if not isinstance(password, str) or not password:
            raise ValueError("Parola boş olamaz.")
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        """Verilen parolanın saklanan parola özetiyle eşleşip eşleşmediğini doğrular."""
        if not self.password_hash or not isinstance(password, str) or not password:
            return False
        return check_password_hash(self.password_hash, password)

    def get_goodness_points(self):
        """Bağışçıların tamamlanmış iyiliklerine göre dinamik puan hesaplar."""
        if self.role != 'donor':
            return 0
        from app.models.listing import Listing
        
        # Teslimatı tamamlanan ('closed') ilanlar da puan kazandırmaya devam eder
        rewarded = Listing.status.in_(('matched', 'closed'))
        # 1. Kendi açtığı bağış ilanının eşleşmiş veya teslim edilmiş olması
        donations_matched = Listing.query.filter_by(created_by=self.id, listing_type='donation').filter(rewarded).count()
        # 2. Başkasının açtığı ihtiyaç ilanını karşılamış olması (yalnızca üstlenmek puan kazandırmaz)
        needs_fulfilled = (
            Listing.query.filter_by(matched_donor_id=self.id, listing_type='need')
            .filter(db.or_(Listing.status == 'closed', Listing.cargo_code_at.isnot(None)))
            .count()
        )
        
        return (donations_matched + needs_fulfilled) * 50

    def to_dict(self, include_private=False):
        """Model verilerini sözlük biçimine dönüştürür."""
        data = {
            "id": self.id,
            "name": self.name,
            "email": self.email,
            "role": self.role,
            "is_verified": self.has_current_verification,
            "disability_summary": self.disability_summary,
            "disability_percentage": self.disability_percentage,
            "disability_group": self.disability_group,
            "report_expiry_date": self.report_expiry_date.isoformat() if self.report_expiry_date else None,
            "goodness_points": self.get_goodness_points(),
            "identity_document_status": self.identity_document_status,
            "disability_report_status": self.disability_report_status,
            "document_classification_status": self.document_classification_status,
            "document_consistency_status": self.document_consistency_status,
            "verification_submitted_at": utc_iso(self.verification_submitted_at),
            "verification_reviewed_at": utc_iso(self.verification_reviewed_at),
            "verification_reviewer_id": self.verification_reviewer_id,
            "donation_eligibility_status": self.donation_eligibility_status,
        }
        if include_private:
            data["phone"] = self.phone
            data["address"] = self.address
            data["phone_verified"] = self.phone_verified_at is not None
            from app.services.notifications import unread_count

            data["unread_notifications"] = unread_count(self.id)
            from app.services import messages

            data["unread_messages"] = messages.unread_count(self)
        return data

    def __repr__(self):
        return f"<User {self.id} ({self.role})>"
