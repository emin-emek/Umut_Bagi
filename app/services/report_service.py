import hashlib
import os
import secrets
from datetime import date, datetime, timedelta, timezone
from cryptography.fernet import Fernet, InvalidToken
from flask import current_app
from werkzeug.exceptions import RequestEntityTooLarge

from app import db
from app.models.report import AuditLog, HealthReport, ManualVerificationRecord

KVKK_CONSENT_VERSION = "kvkk-rapor-v1"
KVKK_CONSENT_TEXT = (
    "6698 sayılı KVKK kapsamında özel nitelikli kişisel veri niteliğindeki engelli sağlık kurulu "
    "raporunuz; yalnızca kimlik/hak sahipliği doğrulama sürecinin yetkili vakıf yöneticisi tarafından "
    "manuel olarak yürütülmesi amacıyla şifrelenerek saklanır. Rapor içeriği hiçbir yapay zekâ veya "
    "üçüncü taraf harici servise gönderilmez, herkese açık dizinlerde tutulmaz ve saklama süresi "
    "(varsayılan 30 gün) dolduğunda sistemden kalıcı olarak silinir."
)

DELIVERY_CONTACT_RETENTION_DAYS = 30
MAX_REPORT_SIZE_BYTES = 5 * 1024 * 1024
VALID_RESULTS = ("verified", "unverified", "insufficient_document")
RESULT_LABELS_TR = {
    "verified": "Doğrulandı",
    "unverified": "Doğrulanamadı",
    "insufficient_document": "Yetersiz belge",
}


def utc_now():
    """SQLite ve PostgreSQL ile uyumlu UTC zaman damgası döndürür."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_consent_text_hash():
    return hashlib.sha256(KVKK_CONSENT_TEXT.encode("utf-8")).hexdigest()


def get_fernet():
    """Ortam değişkeninden/yapılandırmadan REPORT_ENCRYPTION_KEY okuyarak Fernet örneği döndürür."""
    key = current_app.config.get("REPORT_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("REPORT_ENCRYPTION_KEY yapılandırılmamış.")
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    try:
        return Fernet(key_bytes)
    except Exception as exc:
        raise RuntimeError("REPORT_ENCRYPTION_KEY geçerli bir Fernet anahtarı değil.") from exc


def get_storage_dir():
    """Raporların şifreli saklandığı, statik klasör dışındaki dizini döndürür."""
    configured = current_app.config.get("REPORT_STORAGE_DIR")
    storage_dir = configured or os.path.join(current_app.instance_path, "encrypted_reports")
    resolved_storage = os.path.abspath(storage_dir)
    resolved_static = os.path.abspath(os.path.join(current_app.root_path, "static"))

    try:
        if os.path.commonpath([resolved_storage, resolved_static]) == resolved_static:
            raise RuntimeError("Rapor dosyaları app/static dizini altında saklanamaz.")
    except ValueError:
        pass

    os.makedirs(resolved_storage, exist_ok=True)
    return resolved_storage


def validate_pdf_upload(file_storage):
    """Yüklenen dosyanın uzantı, MIME tipi, PDF başlığı ve 5 MB sınırını doğrular."""
    if not file_storage or not file_storage.filename:
        raise ValueError("Lütfen bir PDF dosyası seçin.")

    filename = file_storage.filename.strip()
    if not filename.lower().endswith(".pdf"):
        raise ValueError("Yalnızca .pdf uzantılı dosyalar kabul edilmektedir.")

    mimetype = (file_storage.mimetype or "").lower()
    content_type = (file_storage.content_type or "").lower()
    if mimetype != "application/pdf" or (content_type and not content_type.startswith("application/pdf")):
        raise ValueError("Geçersiz dosya MIME tipi. Yalnızca application/pdf kabul edilmektedir.")

    file_storage.stream.seek(0)
    raw_bytes = file_storage.stream.read(MAX_REPORT_SIZE_BYTES + 1)
    if len(raw_bytes) == 0:
        raise ValueError("Yüklenen PDF dosyası boş olamaz.")
    if len(raw_bytes) > MAX_REPORT_SIZE_BYTES:
        raise RequestEntityTooLarge("Dosya boyutu en fazla 5 MB olabilir.")
    if not raw_bytes.startswith(b"%PDF-"):
        raise ValueError("Dosya içeriği geçerli bir PDF belgesi değil.")

    return raw_bytes


def save_encrypted_report(raw_pdf_bytes):
    """PDF içeriğini Fernet ile şifreler ve tahmin edilemez bir dosya adıyla kaydeder."""
    fernet = get_fernet()
    encrypted_bytes = fernet.encrypt(raw_pdf_bytes)
    storage_filename = f"{secrets.token_hex(32)}.enc"
    target_path = os.path.join(get_storage_dir(), storage_filename)
    with open(target_path, "wb") as handle:
        handle.write(encrypted_bytes)
    return storage_filename


def delete_stored_file(storage_filename):
    """Belirtilen şifreli rapor dosyasını diskten kaldırır."""
    if not storage_filename:
        return
    safe_name = os.path.basename(storage_filename)
    if safe_name != storage_filename:
        return
    file_path = os.path.join(get_storage_dir(), safe_name)
    if os.path.exists(file_path):
        os.remove(file_path)


def read_decrypted_report(report):
    """Şifreli raporu diskten okuyup yalnızca bellek içinde çözer."""
    if not report.storage_filename or report.file_deleted_at is not None:
        raise FileNotFoundError("Rapor dosyasının saklama süresi dolmuş veya dosya silinmiş.")

    safe_name = os.path.basename(report.storage_filename)
    if safe_name != report.storage_filename:
        raise ValueError("Geçersiz dosya yolu.")

    file_path = os.path.join(get_storage_dir(), safe_name)
    if not os.path.exists(file_path):
        raise FileNotFoundError("Şifreli rapor dosyası depolama alanında bulunamadı.")

    with open(file_path, "rb") as handle:
        encrypted_bytes = handle.read()

    try:
        return get_fernet().decrypt(encrypted_bytes)
    except InvalidToken as exc:
        raise RuntimeError("Rapor dosyası çözülemedi; şifreleme anahtarı uyuşmuyor olabilir.") from exc


def record_audit_log(actor_user_id, actor_role, action, report_id=None, listing_id=None, details=None):
    """Denetim kaydı ekler (commit çağıran işlemle bütünleştirilir)."""
    entry = AuditLog(
        actor_user_id=actor_user_id,
        actor_role=actor_role,
        action=action,
        report_id=report_id,
        listing_id=listing_id,
        details=details[:500] if details else None,
    )
    db.session.add(entry)
    return entry


def get_latest_verification_record(report_id):
    """Belirtilen rapor için en güncel manuel doğrulama kaydını döndürür."""
    return (
        ManualVerificationRecord.query.filter_by(report_id=report_id)
        .order_by(
            ManualVerificationRecord.created_at.desc(),
            ManualVerificationRecord.id.desc(),
        )
        .first()
    )


def has_verified_application_for_user(user_id):
    """Kullanıcının yönetici tarafından 'verified' kararı verilmiş bir belge başvurusu olup olmadığını döndürür."""
    from app.models.document_verification import VerificationApplication

    return (
        VerificationApplication.query.filter_by(
            user_id=user_id, official_verification_status="verified"
        ).first()
        is not None
    )


def user_has_active_verification(user_id):
    """Tekil rapor veya belge başvurusu akışlarından herhangi birinde geçerli bir manuel onay arar."""
    from app.models.user import User

    user = db.session.get(User, user_id)
    if user and user.report_expiry_date and user.report_expiry_date < date.today():
        return False
    return (
        get_latest_verified_record_for_user(user_id) is not None
        or has_verified_application_for_user(user_id)
    )


def detach_listing_references(listing_ids):
    """
    Silinecek ilanlara bağlı rapor, başvuru ve denetim kayıtlarının ilan bağlantısını kaldırır.
    SQLite yabancı anahtarları denetlemediği ve silinen kimlikleri yeniden kullanabildiği için gereklidir.
    """
    from app.models.document_verification import VerificationApplication

    if not listing_ids:
        return
    for model in (HealthReport, VerificationApplication, AuditLog):
        model.query.filter(model.listing_id.in_(listing_ids)).update(
            {model.listing_id: None}, synchronize_session=False
        )


def has_verified_record_for_listing(listing_id):
    """
    İlana bağlı en güncel başvurunun (tekil rapor veya belge başvurusu) manuel kararının
    'verified' olup olmadığını denetler. Belge yüklenmemiş boş başvurular dikkate alınmaz.
    """
    from app.models.document_verification import VerificationApplication

    latest_report = (
        HealthReport.query.filter_by(listing_id=listing_id)
        .order_by(HealthReport.uploaded_at.desc(), HealthReport.id.desc())
        .first()
    )
    applications = (
        VerificationApplication.query.filter_by(listing_id=listing_id)
        .order_by(
            VerificationApplication.verification_submitted_at.desc(),
            VerificationApplication.id.desc(),
        )
        .all()
    )
    latest_application = next((a for a in applications if a.has_evidence), None)
    if latest_application and (
        not latest_report
        or latest_application.verification_submitted_at >= latest_report.uploaded_at
    ):
        return latest_application.official_verification_status == "verified"

    if not latest_report or latest_report.status != "verified":
        return False

    latest_record = get_latest_verification_record(latest_report.id)
    return bool(latest_record and latest_record.result == "verified")


def get_latest_verified_record_for_user(user_id):
    """
    Kullanıcı için durumu 'verified' olan ve en güncel manuel doğrulama kaydı
    'verified' sonucunu taşıyan bir raporun doğrulama kaydını döndürür.
    """
    verified_reports = (
        HealthReport.query.filter_by(user_id=user_id, status="verified")
        .order_by(HealthReport.decided_at.desc(), HealthReport.id.desc())
        .all()
    )
    for report in verified_reports:
        latest_record = get_latest_verification_record(report.id)
        if latest_record and latest_record.result == "verified":
            return latest_record
    return None


def discard_application_evidence(application, now=None):
    """
    Kararı verilmiş başvurunun barkodunu, T.C. kimlik numarasını, dosya kayıtlarını ve okunan bilgilerini siler.
    Diskten silinecek dosya adlarını döndürür; dosyalar commit başarılı olduktan sonra silinmelidir.
    """
    filenames = []
    application.report_reference_encrypted = None
    for doc in application.documents:
        if doc.storage_filename:
            filenames.append(doc.storage_filename)
        doc.storage_filename = None
        doc.extracted_fields_encrypted = None
        doc.file_deleted_at = doc.file_deleted_at or now or utc_now()
    return filenames


def _erase_finished_delivery_contacts(now):
    """
    Teslimatı biten ilanlardan telefon ve adresi siler. Alıcı onay vermese bile, kargo kodu girildikten
    DELIVERY_CONTACT_RETENTION_DAYS gün sonra bilgiler silinir (kargo firmasında zaten kayıtlıdır).
    """
    from app.models.listing import Listing

    limit = now - timedelta(days=DELIVERY_CONTACT_RETENTION_DAYS)
    listings = Listing.query.filter(
        db.or_(Listing.status == "closed", db.and_(Listing.status == "matched", Listing.cargo_code_at <= limit)),
        db.or_(Listing.contact_address.isnot(None), Listing.contact_phone.isnot(None),
               Listing.claimer_name.isnot(None), Listing.claimer_phone.isnot(None),
               Listing.claimer_address.isnot(None)),
    ).all()
    for listing in listings:
        listing.erase_contact()
    return len(listings)


def _expire_outdated_verifications(today):
    """Süreli raporunun geçerlilik tarihi geçen kullanıcıların onayını kaldırır."""
    from app.models.user import User

    users = User.query.filter(User.is_verified.is_(True), User.report_expiry_date < today).all()
    for user in users:
        user.is_verified = False
        user.donation_eligibility_status = "not_eligible"
        record_audit_log(
            actor_user_id=None,
            actor_role="system",
            action="verification_expired",
            details=f"Kullanıcı #{user.id} için raporun geçerlilik süresi doldu.",
        )
    return len(users)


def purge_expired_reports(now=None):
    """Saklama süresi dolan şifreli rapor ve belge dosyalarını siler, şifreli OCR verisini imha eder ve audit log'a yazar."""
    from app.models.document_verification import UploadedDocument, VerificationApplication

    current_time = now or utc_now()
    changes = _expire_outdated_verifications(current_time.date())
    changes += _erase_finished_delivery_contacts(current_time)

    # Karar verilmeden saklama süresi dolan barkod ve T.C. kimlik numaraları
    retention_days = int(current_app.config.get("REPORT_RETENTION_DAYS", 30))
    changes += VerificationApplication.query.filter(
        VerificationApplication.report_reference_encrypted.isnot(None),
        VerificationApplication.verification_submitted_at <= current_time - timedelta(days=retention_days),
    ).update({"report_reference_encrypted": None}, synchronize_session=False)

    expired_reports = HealthReport.query.filter(
        HealthReport.retention_expires_at.isnot(None),
        HealthReport.retention_expires_at <= current_time,
        HealthReport.file_deleted_at.is_(None),
    ).all()

    # Eski sürümde alınmış kimlik görüntüleri süreleri beklenmeden imha edilir
    expired_docs = UploadedDocument.query.filter(
        UploadedDocument.file_deleted_at.is_(None),
        db.or_(
            UploadedDocument.retention_expires_at <= current_time,
            UploadedDocument.slot.in_(("id_front", "id_back")),
        ),
    ).all()

    purged_ids = []
    files_to_delete = []
    for report in expired_reports:
        if report.storage_filename:
            files_to_delete.append(report.storage_filename)
        report.file_deleted_at = current_time
        report.storage_filename = None
        record_audit_log(
            actor_user_id=None,
            actor_role="system",
            action="report_file_purged",
            report_id=report.id,
            listing_id=report.listing_id,
            details="Saklama süresi dolan şifreli rapor dosyası temizlendi.",
        )
        purged_ids.append(report.id)

    purged_doc_count = 0
    for doc in expired_docs:
        if doc.storage_filename:
            files_to_delete.append(doc.storage_filename)
        doc.file_deleted_at = current_time
        doc.storage_filename = None
        doc.extracted_fields_encrypted = None
        record_audit_log(
            actor_user_id=None,
            actor_role="system",
            action="document_file_purged",
            listing_id=doc.application.listing_id if doc.application else None,
            details=f"Saklama süresi dolan şifreli belge (#{doc.id}, slot={doc.slot}) ve OCR verisi imha edildi.",
        )
        purged_doc_count += 1

    if purged_ids or purged_doc_count or changes:
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        for storage_filename in files_to_delete:
            delete_stored_file(storage_filename)

    return purged_ids
