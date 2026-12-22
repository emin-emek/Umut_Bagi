import json
from app import db
from app.models.report import utc_now

DOCUMENT_CLASSES = (
    "TC_ID_FRONT",
    "TC_ID_BACK",
    "DISABILITY_REPORT",
    "PASSPORT",
    "DRIVER_LICENSE",
    "OTHER_DOCUMENT",
    "UNKNOWN",
    "UNREADABLE",
)

# Kimlik kartı görüntüsü alınmaz (KVKK veri minimizasyonu; Kurul'un 2025/2120 sayılı ilke kararı)
DOCUMENT_SLOTS = ("disability_report",)

# Raporun nasıl doğrulanacağı: e-Devlet barkodu veya barkodsuz raporun yüklenmesi
VERIFICATION_CHANNELS = ("barcode", "upload")

CONSISTENCY_STATUSES = (
    "pending",
    "MATCH",
    "MISMATCH",
    "INCOMPLETE",
    "UNREADABLE",
    "MANUAL_REVIEW",
)


class VerificationApplication(db.Model):
    """
    Engelli sağlık kurulu raporunun yönetici tarafından doğrulanması için açılan başvuru.
    Kullanıcı ya e-Devlet barkodunu ve T.C. kimlik numarasını verir ya da barkodsuz raporunu yükler.
    Barkod, numara ve dosya karar verildiğinde silinir.

    Önemli: Belge tanıma ve ön kontrol sonucu resmî rapor doğrulaması yerine geçmez.
    """

    __tablename__ = "verification_applications"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    listing_id = db.Column(db.Integer, db.ForeignKey("listings.id", ondelete="SET NULL"), nullable=True, index=True)
    consent_record_id = db.Column(
        db.Integer, db.ForeignKey("consent_records.id", ondelete="RESTRICT"), nullable=False, index=True
    )

    # Bağımsız yönetilen durum alanları
    identity_document_status = db.Column(db.String(32), default="not_submitted", nullable=False)
    disability_report_status = db.Column(db.String(32), default="not_submitted", nullable=False)
    document_classification_status = db.Column(db.String(32), default="pending", nullable=False)
    document_consistency_status = db.Column(db.String(32), default="pending", nullable=False)
    official_verification_status = db.Column(
        db.String(32), default="pending_manual_review", nullable=False
    )
    donation_eligibility_status = db.Column(db.String(32), default="not_eligible", nullable=False)

    verification_channel = db.Column(db.String(16), default="upload", nullable=False)
    # {"barcode", "tc_no"} — Fernet ile şifreli; karar verildiğinde silinir
    report_reference_encrypted = db.Column(db.Text, nullable=True)

    # PII içermeyen karşılaştırma özeti (yalnızca alan adları, benzerlik skorları ve nedenler)
    consistency_summary_json = db.Column(db.Text, nullable=True)
    user_message = db.Column(db.String(500), nullable=True)

    verification_submitted_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    verification_reviewed_at = db.Column(db.DateTime, nullable=True)
    verification_reviewer_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    review_method = db.Column(db.String(100), nullable=True)
    review_reference_note = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    updated_at = db.Column(db.DateTime, default=utc_now, onupdate=utc_now, nullable=False)

    __table_args__ = (
        db.CheckConstraint(
            "document_consistency_status IN ('pending', 'MATCH', 'MISMATCH', 'INCOMPLETE', 'UNREADABLE', 'MANUAL_REVIEW')",
            name="check_app_consistency_status",
        ),
        db.CheckConstraint(
            "official_verification_status IN ('pending_manual_review', 'verified', 'unverified', 'insufficient_document')",
            name="check_app_official_verification_status",
        ),
        db.CheckConstraint(
            "donation_eligibility_status IN ('not_eligible', 'pending_manual_review', 'eligible', 'rejected', 'insufficient_document')",
            name="check_app_donation_eligibility_status",
        ),
    )

    user = db.relationship("User", foreign_keys=[user_id], lazy=True)
    reviewer = db.relationship("User", foreign_keys=[verification_reviewer_id], lazy=True)
    listing = db.relationship("Listing", foreign_keys=[listing_id], lazy=True)
    consent_record = db.relationship("ConsentRecord", foreign_keys=[consent_record_id], lazy=True)
    documents = db.relationship(
        "UploadedDocument",
        back_populates="application",
        order_by=lambda: (UploadedDocument.uploaded_at.desc(), UploadedDocument.id.desc()),
        cascade="all, delete-orphan",
        lazy=True,
    )

    def get_consistency_summary(self):
        if not self.consistency_summary_json:
            return None
        try:
            return json.loads(self.consistency_summary_json)
        except (ValueError, TypeError):
            return None

    def latest_documents_by_slot(self):
        latest = {}
        for doc in self.documents:
            if doc.slot not in latest:
                latest[doc.slot] = doc
        return latest

    @property
    def has_evidence(self):
        """Yöneticinin karar verebileceği bir barkod veya rapor sunulmuş mu? (sonradan silinmiş olabilir)"""
        return self.verification_channel == "barcode" or "disability_report" in self.latest_documents_by_slot()

    def to_user_dict(self):
        """Başvuru sahibine kişisel veri veya iç inceleme notu sızdırmadan durum döndürür."""
        latest = self.latest_documents_by_slot()
        return {
            "id": self.id,
            "listing_id": self.listing_id,
            "verification_channel": self.verification_channel,
            "disability_report_status": self.disability_report_status,
            "document_classification_status": self.document_classification_status,
            "document_consistency_status": self.document_consistency_status,
            "official_verification_status": self.official_verification_status,
            "donation_eligibility_status": self.donation_eligibility_status,
            "user_message": self.user_message,
            "verification_submitted_at": (
                self.verification_submitted_at.isoformat() if self.verification_submitted_at else None
            ),
            "verification_reviewed_at": (
                self.verification_reviewed_at.isoformat() if self.verification_reviewed_at else None
            ),
            "is_official_verification": False,
            "official_verification_notice": (
                "Ön kontrol resmî rapor doğrulaması değildir. "
                "Nihai onay yetkili vakıf yöneticisi tarafından manuel olarak yapılır."
            ),
            "documents": {
                slot: doc.to_safe_dict() for slot, doc in latest.items()
            },
        }

    def to_admin_dict(self):
        """Admin inceleme kuyruğu için PII içermeyen başvuru özeti döndürür."""
        latest = self.latest_documents_by_slot()
        return {
            "id": self.id,
            "user_id": self.user_id,
            "listing_id": self.listing_id,
            "verification_channel": self.verification_channel,
            "disability_report_status": self.disability_report_status,
            "document_classification_status": self.document_classification_status,
            "document_consistency_status": self.document_consistency_status,
            "official_verification_status": self.official_verification_status,
            "donation_eligibility_status": self.donation_eligibility_status,
            "consistency_summary": self.get_consistency_summary(),
            "reference_available": self.report_reference_encrypted is not None,
            "user_message": self.user_message,
            "verification_submitted_at": (
                self.verification_submitted_at.isoformat() if self.verification_submitted_at else None
            ),
            "verification_reviewed_at": (
                self.verification_reviewed_at.isoformat() if self.verification_reviewed_at else None
            ),
            "verification_reviewer_id": self.verification_reviewer_id,
            "review_method": self.review_method,
            "manual_notice": (
                "Belge tanıma ve tutarlılık sonucu yalnızca ön kontrol niteliğindedir; "
                "resmî doğrulama yetkili yönetici tarafından manuel gerçekleştirilir."
            ),
            "documents": {
                slot: doc.to_admin_dict() for slot, doc in latest.items()
            },
        }


class UploadedDocument(db.Model):
    """Fernet ile şifrelenerek saklanan tekil belge (sağlık kurulu raporu)."""

    __tablename__ = "uploaded_documents"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    application_id = db.Column(
        db.Integer, db.ForeignKey("verification_applications.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    slot = db.Column(db.String(32), nullable=False)
    file_sha256 = db.Column(db.String(64), nullable=False, index=True)
    mime_type = db.Column(db.String(64), nullable=False)
    file_size_bytes = db.Column(db.Integer, nullable=False)
    page_count = db.Column(db.Integer, default=1, nullable=False)
    storage_filename = db.Column(db.String(128), nullable=True)

    predicted_class = db.Column(db.String(32), nullable=False)
    classification_confidence = db.Column(db.Float, default=0.0, nullable=False)
    confidence_tier = db.Column(db.String(16), default="low", nullable=False)
    quality_score = db.Column(db.Float, default=0.0, nullable=False)
    ocr_confidence = db.Column(db.Float, default=0.0, nullable=False)
    ocr_engine_name = db.Column(db.String(64), nullable=True)

    # Hassas OCR verileri veritabanında yalnızca Fernet ile şifreli tutulur
    extracted_fields_encrypted = db.Column(db.Text, nullable=True)
    # Yalnızca PII içermeyen meta veriler (hangi alanlar okundu, kalite uyarıları vb.)
    extracted_summary_json = db.Column(db.Text, nullable=True)
    processing_status = db.Column(db.String(32), default="processed", nullable=False)

    uploaded_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    retention_expires_at = db.Column(db.DateTime, nullable=True)
    file_deleted_at = db.Column(db.DateTime, nullable=True)

    __table_args__ = (
        db.CheckConstraint(
            "slot IN ('id_front', 'id_back', 'disability_report')",
            name="check_uploaded_document_slot",
        ),
        db.CheckConstraint(
            "predicted_class IN ('TC_ID_FRONT', 'TC_ID_BACK', 'DISABILITY_REPORT', 'PASSPORT', 'DRIVER_LICENSE', 'OTHER_DOCUMENT', 'UNKNOWN', 'UNREADABLE')",
            name="check_uploaded_document_class",
        ),
        db.CheckConstraint(
            "confidence_tier IN ('high', 'medium', 'low')",
            name="check_uploaded_document_confidence_tier",
        ),
    )

    application = db.relationship("VerificationApplication", back_populates="documents", lazy=True)

    def get_extracted_summary(self):
        if not self.extracted_summary_json:
            return {}
        try:
            return json.loads(self.extracted_summary_json)
        except (ValueError, TypeError):
            return {}

    def to_safe_dict(self):
        return {
            "id": self.id,
            "slot": self.slot,
            "mime_type": self.mime_type,
            "file_size_bytes": self.file_size_bytes,
            "page_count": self.page_count,
            "predicted_class": self.predicted_class,
            "classification_confidence": round(float(self.classification_confidence or 0.0), 4),
            "confidence_tier": self.confidence_tier,
            "quality_score": round(float(self.quality_score or 0.0), 4),
            "ocr_confidence": round(float(self.ocr_confidence or 0.0), 4),
            "processing_status": self.processing_status,
            "summary": self.get_extracted_summary(),
            "uploaded_at": self.uploaded_at.isoformat() if self.uploaded_at else None,
        }

    def to_admin_dict(self):
        data = self.to_safe_dict()
        data.update(
            {
                "ocr_engine_name": self.ocr_engine_name,
                "file_available": bool(self.storage_filename and self.file_deleted_at is None),
                "retention_expires_at": (
                    self.retention_expires_at.isoformat() if self.retention_expires_at else None
                ),
            }
        )
        return data
