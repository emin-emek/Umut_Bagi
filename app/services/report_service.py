import hashlib
import os
import secrets
from datetime import datetime, timezone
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


def has_verified_record_for_listing(listing_id):
    """
    İlan için en güncel raporun durumunun 'verified' ve bu raporun en güncel
    manuel doğrulama kaydının sonucunun 'verified' olup olmadığını denetler.
    """
    latest_report = (
        HealthReport.query.filter_by(listing_id=listing_id)
        .order_by(HealthReport.uploaded_at.desc(), HealthReport.id.desc())
        .first()
    )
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


def purge_expired_reports(now=None):
    """Saklama süresi dolan şifreli rapor dosyalarını siler ve audit log'a yazar."""
    current_time = now or utc_now()
    expired_reports = HealthReport.query.filter(
        HealthReport.retention_expires_at.isnot(None),
        HealthReport.retention_expires_at <= current_time,
        HealthReport.file_deleted_at.is_(None),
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

    if purged_ids:
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            raise
        for storage_filename in files_to_delete:
            delete_stored_file(storage_filename)

    return purged_ids
