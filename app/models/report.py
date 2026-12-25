from datetime import datetime, timedelta, timezone
from app import db


def utc_now():
    """SQLite ve PostgreSQL ile uyumlu UTC zaman damgası üretir."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


# Türkiye 2016'dan beri yaz saati uygulamaz; sabit fark, saat dilimi verisi olmayan sistemde de çalışır
_TURKEY_OFFSET = timedelta(hours=3)


def turkey_date(utc_value=None):
    """
    Verilen UTC zamanının (boşsa şimdinin) Türkiye'deki tarihi. Rapor geçerliliği gibi gün hesaplarında kullanılır;
    sunucunun saat dilimine bakılırsa gece 00:00-03:00 arasında bir önceki gün sayılabilir.
    """
    return ((utc_value or utc_now()) + _TURKEY_OFFSET).date()


def utc_iso(value):
    """Kayıttaki UTC zamanı "Z" ekiyle yazar; ek olmazsa tarayıcı saati yerel sanıp 3 saat geri gösterir."""
    return value.isoformat() + "Z" if value else None


class ConsentRecord(db.Model):
    """KVKK açık rıza metni onay kaydı."""

    __tablename__ = "consent_records"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    consent_version = db.Column(db.String(50), nullable=False)
    consent_text_hash = db.Column(db.String(64), nullable=False)
    accepted_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    def to_dict(self):
        return {
            "id": self.id,
            "user_id": self.user_id,
            "consent_version": self.consent_version,
            "accepted_at": utc_iso(self.accepted_at),
        }


class HealthReport(db.Model):
    """Şifreli olarak saklanan engelli sağlık kurulu raporu kaydı."""

    __tablename__ = "health_reports"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("listings.id", ondelete="SET NULL"), nullable=True, index=True)
    consent_record_id = db.Column(
        db.Integer, db.ForeignKey("consent_records.id", ondelete="RESTRICT"), nullable=False, index=True
    )
    storage_filename = db.Column(db.String(128), nullable=True)
    file_size_bytes = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(32), default="pending", nullable=False)
    user_notice = db.Column(db.String(500), nullable=False)
    uploaded_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    decided_at = db.Column(db.DateTime, nullable=True)
    retention_expires_at = db.Column(db.DateTime, nullable=True)
    file_deleted_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.CheckConstraint(
            "status IN ('pending', 'verified', 'unverified', 'insufficient_document')",
            name="check_health_report_status",
        ),
    )

    user = db.relationship("User", foreign_keys=[user_id], lazy=True)
    listing = db.relationship("Listing", foreign_keys=[listing_id], back_populates="reports", lazy=True)
    consent_record = db.relationship("ConsentRecord", foreign_keys=[consent_record_id], lazy=True)
    verification_records = db.relationship(
        "ManualVerificationRecord",
        back_populates="report",
        order_by=lambda: (
            ManualVerificationRecord.created_at.desc(),
            ManualVerificationRecord.id.desc(),
        ),
        cascade="all, delete-orphan",
        lazy=True,
    )

    def to_admin_queue_dict(self):
        """Admin kuyruğu için yalnızca gerekli ve asgari alanları döndürür (ad/TC/telefon hariç)."""
        latest = self.verification_records[0].to_dict() if self.verification_records else None
        return {
            "id": self.id,
            "uploaded_at": utc_iso(self.uploaded_at),
            "status": self.status,
            "user_id": self.user_id,
            "listing_id": self.listing_id,
            "decided_at": utc_iso(self.decided_at),
            "retention_expires_at": utc_iso(self.retention_expires_at),
            "file_available": bool(self.storage_filename and self.file_deleted_at is None),
            "is_manual_process": True,
            "manual_notice": "Bu doğrulama adımı otomatik yapılmaz; yalnızca yönetici tarafından manuel gerçekleştirilir.",
            "latest_verification": latest,
        }

    def to_user_dict(self):
        """Başvuru sahibine kişisel doğrulama detaylarını sızdırmadan durum bilgisi döndürür."""
        return {
            "id": self.id,
            "listing_id": self.listing_id,
            "status": self.status,
            "user_notice": self.user_notice,
            "uploaded_at": utc_iso(self.uploaded_at),
            "decided_at": utc_iso(self.decided_at),
            "is_manual_process": True,
        }


class ManualVerificationRecord(db.Model):
    """Yöneticinin manuel doğrulama kaydı (devlet sistemine otomatik erişim yoktur)."""

    __tablename__ = "manual_verification_records"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    report_id = db.Column(db.Integer, db.ForeignKey("health_reports.id", ondelete="CASCADE"), nullable=False, index=True)
    admin_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    result = db.Column(db.String(32), nullable=False)
    verification_method = db.Column(db.String(100), nullable=False)
    reference_note = db.Column(db.String(500), nullable=True)
    verified_at = db.Column(db.DateTime, nullable=False)
    is_manual = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    __table_args__ = (
        db.CheckConstraint(
            "result IN ('verified', 'unverified', 'insufficient_document')",
            name="check_manual_verification_result",
        ),
    )

    report = db.relationship("HealthReport", back_populates="verification_records", lazy=True)

    def to_dict(self):
        return {
            "id": self.id,
            "report_id": self.report_id,
            "admin_user_id": self.admin_user_id,
            "result": self.result,
            "verification_method": self.verification_method,
            "reference_note": self.reference_note,
            "verified_at": utc_iso(self.verified_at),
            "is_manual": self.is_manual,
            "created_at": utc_iso(self.created_at),
        }


class AuditLog(db.Model):
    """Rapor erişim, karar ve silme olaylarını kaydeden denetim izi."""

    __tablename__ = "audit_logs"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    actor_user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    actor_role = db.Column(db.String(50), nullable=False)
    action = db.Column(db.String(64), nullable=False)
    report_id = db.Column(db.Integer, db.ForeignKey("health_reports.id", ondelete="SET NULL"), nullable=True, index=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("listings.id", ondelete="SET NULL"), nullable=True, index=True)
    details = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False, index=True)

    def to_dict(self):
        return {
            "id": self.id,
            "actor_user_id": self.actor_user_id,
            "actor_role": self.actor_role,
            "action": self.action,
            "report_id": self.report_id,
            "listing_id": self.listing_id,
            "details": self.details,
            "created_at": utc_iso(self.created_at),
        }
