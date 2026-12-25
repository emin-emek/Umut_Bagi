import json
import re
from datetime import date, datetime, timedelta, timezone
from flask import Blueprint, Response, current_app, g, jsonify, request
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import RequestEntityTooLarge

from app import db
from app.models.document_verification import (
    DOCUMENT_SLOTS,
    UploadedDocument,
    VerificationApplication,
)
from app.models.listing import Listing
from app.models.report import turkey_date
from app.privacy import (
    REPORT_CONSENT_TEXT,
    REPORT_CONSENT_VERSION,
    add_consent_record,
    add_notice_record,
    is_accepted,
)
from app.security import admin_required, clean_text, get_json_dict, login_required, rate_limit
from app.services.documents.consistency import (
    USER_MESSAGES,
    check_report_against_account,
)
from app.services.documents.extractors import validate_tc_kimlik_no
from app.services.documents.file_security import (
    decrypt_extracted_fields,
    encrypt_extracted_fields,
    get_document_limits,
    sanitize_log_text,
    validate_document_upload,
)
from app.services.documents.pipeline import analyze_validated_upload
from app.services.identity import IdentityAlreadyUsed, claim_identity, identity_conflict_message
from app.services.notifications import notify
from app.services.report_service import (
    RESULT_LABELS_TR,
    VALID_RESULTS,
    delete_stored_file,
    discard_application_evidence,
    get_fernet,
    get_storage_dir,
    record_audit_log,
    save_encrypted_report,
    user_has_active_verification,
    utc_now,
)

documents_bp = Blueprint("documents", __name__)

# Bu sınıflardan biri tanınırsa dosya hiç kaydedilmez
IDENTITY_CLASSES = ("TC_ID_FRONT", "TC_ID_BACK", "PASSPORT", "DRIVER_LICENSE")

_BARCODE_PATTERN = re.compile(r"^[A-Z0-9-]{8,40}$")


def _parse_report_reference(data):
    """İstekteki e-Devlet barkodu ve T.C. kimlik numarasını doğrular; ikisi de boşsa None döndürür."""
    barcode = re.sub(r"\s+", "", clean_text(data.get("barcode"))).upper()
    tc_no = re.sub(r"\s+", "", clean_text(data.get("tc_no")))
    if not barcode and not tc_no:
        return None
    if not _BARCODE_PATTERN.match(barcode):
        raise ValueError("Barkod numarasını raporun üzerinde yazdığı gibi girin.")
    if not validate_tc_kimlik_no(tc_no)[0]:
        raise ValueError("T.C. kimlik numarası geçerli değil. 11 haneyi kontrol edin.")
    return {"barcode": barcode, "tc_no": tc_no}


def _parse_review_date(raw_value):
    if not raw_value:
        return utc_now()
    try:
        parsed = datetime.fromisoformat(str(raw_value).strip())
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError as exc:
        raise ValueError("Geçersiz tarih formatı. ISO tarih kullanın (YYYY-MM-DD).") from exc


def _read_encrypted_document_bytes(doc: UploadedDocument) -> bytes:
    import os
    from cryptography.fernet import InvalidToken

    if not doc.storage_filename or doc.file_deleted_at is not None:
        raise FileNotFoundError("Belge dosyasının saklama süresi dolmuş veya dosya silinmiş.")

    safe_name = os.path.basename(doc.storage_filename)
    if safe_name != doc.storage_filename:
        raise ValueError("Geçersiz dosya yolu.")

    file_path = os.path.join(get_storage_dir(), safe_name)
    if not os.path.exists(file_path):
        raise FileNotFoundError("Şifreli belge dosyası depolama alanında bulunamadı.")

    with open(file_path, "rb") as handle:
        encrypted_bytes = handle.read()

    try:
        return get_fernet().decrypt(encrypted_bytes)
    except InvalidToken as exc:
        raise RuntimeError("Belge dosyası çözülemedi.") from exc


def _compute_slot_status(doc: UploadedDocument) -> str:
    if doc.processing_status == "unreadable":
        return "unreadable"
    if doc.processing_status == "wrong_document":
        return "wrong_document"
    if doc.processing_status == "low_confidence":
        return "low_confidence"
    if doc.confidence_tier == "medium":
        return "manual_review"
    return "recognized"


def _sync_application_and_user_statuses(application: VerificationApplication):
    """
    Başvuru üzerindeki belgelerin bağımsız sınıflandırma durumlarını günceller ve
    kullanıcı kaydındaki ilgili durum sütunlarını senkronize eder.
    Resmî doğrulama durumu burada ASLA otomatik olarak 'verified' yapılmaz.
    """
    latest = application.latest_documents_by_slot()
    report_doc = latest.get("disability_report")

    # Kimlik belgesi artık alınmıyor; sütun eski kayıtlarla uyum için duruyor
    application.identity_document_status = "not_submitted"

    # Engelli raporu durumu (resmî onay zaten verilmişse koru)
    if application.official_verification_status == "verified":
        application.disability_report_status = "officially_verified"
    elif application.official_verification_status == "unverified":
        application.disability_report_status = "officially_rejected"
    elif application.official_verification_status == "insufficient_document":
        application.disability_report_status = "insufficient_document"
    elif application.verification_channel == "barcode":
        application.disability_report_status = "barcode_submitted"
    elif not report_doc:
        application.disability_report_status = "not_submitted"
    else:
        application.disability_report_status = _compute_slot_status(report_doc)

    # Genel belge sınıflandırma durumu
    uploaded = list(latest.values())
    if not uploaded:
        application.document_classification_status = "pending"
    elif any(d.processing_status in ("wrong_document", "unreadable") for d in uploaded):
        application.document_classification_status = "failed"
    elif any(d.confidence_tier == "low" for d in uploaded):
        application.document_classification_status = "low_confidence"
    elif any(d.confidence_tier == "medium" for d in uploaded):
        application.document_classification_status = "medium_confidence"
    else:
        application.document_classification_status = "high_confidence"

    # Kullanıcı kaydı her zaman en son başvuruyu yansıtır (eski başvurunun kararı yenisini ezmez)
    user = application.user
    if user is not None:
        source = (
            VerificationApplication.query.filter_by(user_id=user.id)
            .order_by(VerificationApplication.id.desc())
            .first()
        ) or application
        user.identity_document_status = source.identity_document_status
        user.disability_report_status = source.disability_report_status
        user.document_classification_status = source.document_classification_status
        user.document_consistency_status = source.document_consistency_status
        user.verification_submitted_at = source.verification_submitted_at
        user.verification_reviewed_at = source.verification_reviewed_at
        user.verification_reviewer_id = source.verification_reviewer_id
        # Geçerli bir manuel onay varken yeni bir başvuru açmak hak sahipliğini düşürmez
        user.donation_eligibility_status = (
            "eligible"
            if user_has_active_verification(user.id)
            else source.donation_eligibility_status
        )


def _reject_if_already_decided(application: VerificationApplication):
    """Yönetici kararı verilmiş başvurunun belgeleri veya sonucu sonradan değiştirilemez."""
    if application.official_verification_status == "pending_manual_review":
        return None
    return (
        jsonify(
            {"error": "Bu başvuru için yönetici kararı verilmiş. Lütfen yeni bir başvuru oluşturun."}
        ),
        409,
    )


@documents_bp.route("/documents/config", methods=["GET"])
def get_document_config():
    """Dosya sınırlarını, desteklenen biçimleri ve rapor için açık rıza metnini döndürür."""
    limits = get_document_limits()
    return (
        jsonify(
            {
                "consent_version": REPORT_CONSENT_VERSION,
                "consent_text": REPORT_CONSENT_TEXT,
                "supported_formats": ["JPEG", "JPG", "PNG", "PDF"],
                "max_image_bytes": limits["max_image_bytes"],
                "max_pdf_bytes": limits["max_pdf_bytes"],
                "max_pdf_pages": limits["max_pdf_pages"],
                "report_retention_days": int(current_app.config.get("REPORT_RETENTION_DAYS", 30)),
                "retention_legal_notice": (
                    "Saklama süreleri yapılandırılabilirdir ve canlı kullanıma geçilmeden önce "
                    "KVKK bakımından hukuki değerlendirmeden geçirilmelidir."
                ),
                "official_verification_disclaimer": (
                    "Ön kontrol resmî doğrulama değildir. Belge türünün tanınması veya adın eşleşmesi "
                    "raporun gerçek olduğunu kanıtlamaz."
                ),
            }
        ),
        200,
    )


def _covered_needs(application, *statuses):
    """
    Başvurunun kapsadığı ihtiyaç ilanları. Rapor kişiye aittir: başvuru belirli bir ilana bağlanmadıysa
    karar, kişinin verilen durumlardaki bütün ihtiyaç ilanlarına uygulanır.
    """
    if application.listing:
        return [application.listing]
    return Listing.query.filter(
        Listing.created_by == application.user_id,
        Listing.listing_type == "need",
        Listing.approval_status.in_(statuses),
    ).all()


@documents_bp.route("/documents/applications", methods=["POST"])
@login_required
@rate_limit("doc_app_create", "DOC_UPLOAD_RATE_LIMIT", "DOC_UPLOAD_RATE_WINDOW_SECONDS", 30, 300)
def create_verification_application():
    """
    Rapor onayı başvurusu açar. Barkod ve T.C. kimlik numarası verilmişse başvuru doğrudan yöneticiye
    gider; verilmemişse kullanıcı barkodsuz raporunu ayrıca yükler.
    """
    if g.current_user.role != "disabled":
        return jsonify({"error": "Yalnızca ihtiyaç sahibi kullanıcılar belge doğrulama başvurusu oluşturabilir."}), 403

    data = get_json_dict() if request.is_json else request.form
    if not is_accepted(data.get("notice_read")):
        return jsonify({"error": "Devam etmek için aydınlatma metnini okuduğunuzu belirtin."}), 400
    if not is_accepted(data.get("consent_accepted")):
        return jsonify({"error": "Raporunuzu inceleyebilmemiz için açık rızanız gerekiyor."}), 400

    try:
        reference = _parse_report_reference(data)
        encrypted_reference = encrypt_extracted_fields(reference) if reference else None
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400
    except RuntimeError:
        return jsonify({"error": "Belge şifreleme yapılandırması hazır değil."}), 500

    listing = None
    raw_listing_id = clean_text(data.get("listing_id"))
    if raw_listing_id:
        try:
            listing_id_int = int(raw_listing_id)
        except ValueError:
            return jsonify({"error": "Geçersiz ilan kimliği."}), 400
        listing = db.session.get(Listing, listing_id_int)
        if not listing:
            return jsonify({"error": "İlişkili ilan bulunamadı."}), 404
        if listing.created_by != g.current_user.id:
            return jsonify({"error": "Yalnızca kendi ilanınız için belge başvurusu oluşturabilirsiniz."}), 403
        if listing.listing_type != "need":
            return jsonify({"error": "Belge başvurusu yalnızca ihtiyaç ilanlarına bağlanabilir."}), 400

    now = utc_now()
    try:
        add_notice_record(g.current_user.id)
        consent = add_consent_record(g.current_user.id, REPORT_CONSENT_VERSION, REPORT_CONSENT_TEXT)
        db.session.flush()

        application = VerificationApplication(
            user_id=g.current_user.id,
            listing_id=listing.id if listing else None,
            consent_record_id=consent.id,
            verification_channel="barcode" if reference else "upload",
            report_reference_encrypted=encrypted_reference,
            identity_document_status="not_submitted",
            disability_report_status="not_submitted",
            document_classification_status="pending",
            document_consistency_status="pending",
            official_verification_status="pending_manual_review",
            donation_eligibility_status="pending_manual_review",
            verification_submitted_at=now,
            user_message=(
                "Barkodunuz yöneticiye iletildi. Karar verilince burada göreceksiniz." if reference else None
            ),
        )
        db.session.add(application)
        # Reddedilen ilan için yeni başvuru, tekil rapor akışında olduğu gibi ilanı yeniden incelemeye alır
        for need in _covered_needs(application, "rejected", "insufficient_document"):
            need.approval_status = "pending_verification"
            need.rejection_reason = None
        db.session.flush()

        _sync_application_and_user_statuses(application)

        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_application_created",
            listing_id=application.listing_id,
            details=sanitize_log_text(f"Belge doğrulama başvurusu #{application.id} başlatıldı."),
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Başvuru oluşturulurken bir sunucu hatası oluştu."}), 500

    return (
        jsonify(
            {
                "message": (
                    "Başvurunuz yöneticiye iletildi."
                    if reference
                    else "Başvurunuz oluşturuldu. Raporunuzu yükleyebilirsiniz."
                ),
                "application": application.to_user_dict(),
            }
        ),
        201,
    )


@documents_bp.route("/documents/applications/<int:application_id>/upload", methods=["POST"])
@login_required
@rate_limit("doc_upload", "DOC_UPLOAD_RATE_LIMIT", "DOC_UPLOAD_RATE_WINDOW_SECONDS", 30, 300)
def upload_application_document(application_id):
    """
    Barkodu olmayan engelli sağlık kurulu raporunu yükler (kimlik görüntüsü kabul edilmez):
      1. Format/MIME/magic-bytes/boyut/PDF sayfa doğrulaması
      2. Günlük kullanıcı kotası ve SHA-256 tekrarlı yükleme engeli
      3. Ön işleme, görsel kalite kontrolü, yerel OCR, 8-sınıflı sınıflandırma ve alan çıkarma
      4. Fernet ile şifreli depolama (app/static dışı) ve şifreli OCR kaydı
    """
    if g.current_user.role != "disabled":
        return jsonify({"error": "Yalnızca ihtiyaç sahibi kullanıcılar belge yükleyebilir."}), 403

    application = db.session.get(VerificationApplication, application_id)
    if not application:
        return jsonify({"error": "Belge doğrulama başvurusu bulunamadı."}), 404
    if application.user_id != g.current_user.id:
        return jsonify({"error": "Yalnızca kendi başvurunuza belge yükleyebilirsiniz."}), 403
    decided_response = _reject_if_already_decided(application)
    if decided_response is not None:
        return decided_response

    slot = (request.form.get("slot") or "").strip().lower()
    if slot not in DOCUMENT_SLOTS:
        return jsonify({"error": "Yalnızca engelli sağlık kurulu raporu yüklenebilir. Kimlik görüntüsü almıyoruz."}), 400
    if application.verification_channel == "barcode":
        return jsonify({"error": "Bu başvuru barkodla yapıldı, dosya yüklemeniz gerekmiyor."}), 409

    # Kullanıcı bazlı günlük yükleme kotası
    daily_limit = int(current_app.config.get("DOC_DAILY_USER_UPLOAD_LIMIT", 50))
    since_24h = utc_now() - timedelta(hours=24)
    recent_count = UploadedDocument.query.filter(
        UploadedDocument.user_id == g.current_user.id,
        UploadedDocument.uploaded_at >= since_24h,
    ).count()
    if recent_count >= daily_limit:
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_upload_quota_exceeded",
            listing_id=application.listing_id,
            details=sanitize_log_text(f"Günlük belge yükleme limiti aşıldı (başvuru #{application.id})."),
        )
        db.session.commit()
        return jsonify({"error": "Günlük belge yükleme sınırına ulaştınız. Lütfen daha sonra tekrar deneyin."}), 429

    if "file" not in request.files:
        return jsonify({"error": "Lütfen yüklenecek belge dosyasını seçin."}), 400

    try:
        validated = validate_document_upload(request.files["file"])
    except RequestEntityTooLarge:
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_upload_rejected",
            listing_id=application.listing_id,
            details=sanitize_log_text(f"Dosya boyut sınırı aşıldı (başvuru #{application.id}, slot={slot})."),
        )
        db.session.commit()
        raise
    except ValueError as exc:
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_upload_rejected",
            listing_id=application.listing_id,
            details=sanitize_log_text(f"Geçersiz dosya (başvuru #{application.id}, slot={slot}): {exc}"),
        )
        db.session.commit()
        return jsonify({"error": str(exc)}), 400

    # Aynı dosya hash'i (farklı isimle bile yüklense) kontrolü -> gereksiz OCR'ı önle
    # Yalnızca alanların güncel ve dosyası duran belgeleri dikkate alınır; değiştirilmiş veya süresi
    # dolmuş belgeler yeniden yüklenebilir. Yanlış alana konmuş belge doğru alanına yüklenebilir.
    existing_same_hash = None
    for current_slot, current_doc in application.latest_documents_by_slot().items():
        if current_doc.file_sha256 != validated.file_sha256 or current_doc.file_deleted_at is not None:
            continue
        if current_slot == slot:
            existing_same_hash = current_doc
            break
        if current_doc.processing_status != "wrong_document":
            existing_same_hash = current_doc
    if existing_same_hash is not None:
        if existing_same_hash.slot == slot:
            record_audit_log(
                actor_user_id=g.current_user.id,
                actor_role=g.current_user.role,
                action="document_duplicate_skipped",
                listing_id=application.listing_id,
                details=sanitize_log_text(
                    f"Tekrarlı yükleme atlandı (başvuru #{application.id}, slot={slot}, doc=#{existing_same_hash.id})."
                ),
            )
            db.session.commit()
            return (
                jsonify(
                    {
                        "duplicate": True,
                        "message": USER_MESSAGES["DUPLICATE_FILE"],
                        "document": existing_same_hash.to_safe_dict(),
                        "application": application.to_user_dict(),
                        "steps": [
                            {"step": 1, "label": "Dosya yükleniyor.", "status": "completed"},
                            {"step": 2, "label": "Aynı dosya zaten işlendi (OCR tekrarlanmadı).", "status": "completed"},
                        ],
                    }
                ),
                200,
            )

        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_duplicate_cross_slot_blocked",
            listing_id=application.listing_id,
            details=sanitize_log_text(
                f"Aynı dosya farklı slota yüklenmeye çalışıldı (başvuru #{application.id}, "
                f"mevcut={existing_same_hash.slot}, yeni={slot})."
            ),
        )
        db.session.commit()
        return (
            jsonify(
                {
                    "duplicate": True,
                    "error": (
                        "Bu dosya başka bir belge alanına zaten yüklenmiş. "
                        "Lütfen bu alan için istenen farklı belgeyi yükleyin."
                    ),
                }
            ),
            409,
        )

    # Gerçek backend ön işleme + OCR + sınıflandırma + alan çıkarma
    limits = get_document_limits()
    try:
        analysis = analyze_validated_upload(
            validated=validated,
            slot=slot,
            max_pages=limits["max_pdf_pages"],
            account_name=g.current_user.name,
        )
    except Exception as exc:
        current_app.logger.error(
            "Belge analiz hatası (app_id=%s, slot=%s): %s",
            application.id,
            slot,
            sanitize_log_text(str(exc)),
        )
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_processing_error",
            listing_id=application.listing_id,
            details=sanitize_log_text(f"Belge işleme hatası (başvuru #{application.id}, slot={slot})."),
        )
        db.session.commit()
        return jsonify({"error": "Belge işlenirken beklenmeyen bir hata oluştu. Lütfen tekrar deneyin."}), 500

    if analysis.classification.predicted_class in IDENTITY_CLASSES:
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="identity_document_refused",
            listing_id=application.listing_id,
            details=sanitize_log_text(f"Kimlik belgesi kaydedilmeden reddedildi (başvuru #{application.id})."),
        )
        db.session.commit()
        return jsonify({"error": USER_MESSAGES["IDENTITY_DOCUMENT"]}), 400

    try:
        storage_filename = save_encrypted_report(validated.raw_bytes)
        encrypted_fields = encrypt_extracted_fields(analysis.extracted_fields)
    except RuntimeError:
        return jsonify({"error": "Belge şifreleme yapılandırması hazır değil."}), 500

    now = utc_now()
    retention_days = int(current_app.config.get("REPORT_RETENTION_DAYS", 30))

    try:
        doc = UploadedDocument(
            application_id=application.id,
            user_id=g.current_user.id,
            slot=slot,
            file_sha256=validated.file_sha256,
            mime_type=validated.mime_type,
            file_size_bytes=validated.file_size_bytes,
            page_count=validated.page_count,
            storage_filename=storage_filename,
            predicted_class=analysis.classification.predicted_class,
            classification_confidence=analysis.classification.confidence,
            confidence_tier=analysis.classification.confidence_tier,
            quality_score=analysis.quality_score,
            ocr_confidence=analysis.ocr.avg_confidence,
            ocr_engine_name=analysis.ocr.engine_name,
            extracted_fields_encrypted=encrypted_fields,
            extracted_summary_json=json.dumps(analysis.non_pii_summary, ensure_ascii=False),
            processing_status=analysis.processing_status,
            uploaded_at=now,
            retention_expires_at=now + timedelta(days=retention_days),
        )
        db.session.add(doc)
        db.session.flush()
        db.session.expire(application, ["documents"])

        # Önceki tutarlılık sonucu artık güncel belgeleri yansıtmaz
        application.document_consistency_status = "pending"
        application.consistency_summary_json = None
        application.user_message = analysis.user_message
        _sync_application_and_user_statuses(application)

        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_uploaded",
            listing_id=application.listing_id,
            details=sanitize_log_text(
                f"Belge yüklendi (başvuru #{application.id}, slot={slot}, "
                f"sınıf={doc.predicted_class}, güven={doc.classification_confidence:.2f}, "
                f"durum={doc.processing_status})."
            ),
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        delete_stored_file(storage_filename)
        return jsonify({"error": "Belge kaydedilirken bir sunucu hatası oluştu."}), 500

    return (
        jsonify(
            {
                "duplicate": False,
                "message": analysis.user_message,
                "steps": analysis.steps,
                "document": doc.to_safe_dict(),
                "application": application.to_user_dict(),
            }
        ),
        201,
    )


@documents_bp.route("/documents/applications/<int:application_id>/evaluate", methods=["POST"])
@login_required
@rate_limit("doc_eval", "DOC_UPLOAD_RATE_LIMIT", "DOC_UPLOAD_RATE_WINDOW_SECONDS", 30, 300)
def evaluate_application_consistency(application_id):
    """
    Yüklenen rapordaki adı hesap sahibinin adıyla karşılaştırır (Adım 5 & 6).
    ÖNEMLİ: Sonuç MATCH olsa dahi resmî doğrulama yapılmış sayılmaz;
    başvuru manuel yönetici inceleme aşamasına alınır.
    """
    if g.current_user.role != "disabled":
        return jsonify({"error": "Yalnızca ihtiyaç sahibi kullanıcılar başvurusunu değerlendirebilir."}), 403

    application = db.session.get(VerificationApplication, application_id)
    if not application:
        return jsonify({"error": "Belge doğrulama başvurusu bulunamadı."}), 404
    if application.user_id != g.current_user.id:
        return jsonify({"error": "Yalnızca kendi başvurunuzu değerlendirebilirsiniz."}), 403
    decided_response = _reject_if_already_decided(application)
    if decided_response is not None:
        return decided_response

    latest = application.latest_documents_by_slot()

    def _build_doc_input(doc_obj):
        if doc_obj is None:
            return None
        return {
            "predicted_class": doc_obj.predicted_class,
            "confidence_tier": doc_obj.confidence_tier,
            "extracted": decrypt_extracted_fields(doc_obj.extracted_fields_encrypted) or {},
        }

    consistency = check_report_against_account(
        _build_doc_input(latest.get("disability_report")), g.current_user.name
    )

    try:
        application.document_consistency_status = consistency.status
        application.consistency_summary_json = json.dumps(
            consistency.to_safe_summary(), ensure_ascii=False
        )
        application.user_message = consistency.user_message
        # Tutarlılık sonucu ne olursa olsun resmî doğrulama yöneticiye bırakılır
        if application.official_verification_status == "pending_manual_review":
            application.donation_eligibility_status = "pending_manual_review"
        _sync_application_and_user_statuses(application)

        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_consistency_evaluated",
            listing_id=application.listing_id,
            details=sanitize_log_text(
                f"Tutarlılık değerlendirildi (başvuru #{application.id}, sonuç={consistency.status})."
            ),
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Tutarlılık sonucu kaydedilirken hata oluştu."}), 500

    steps = [
        {"step": 5, "label": "Hesabınızla karşılaştırılıyor.", "status": "completed"},
        {"step": 6, "label": "Sonuç oluşturuluyor.", "status": "completed"},
    ]
    return (
        jsonify(
            {
                "message": consistency.user_message,
                "consistency": consistency.to_safe_summary(),
                "steps": steps,
                "application": application.to_user_dict(),
            }
        ),
        200,
    )


@documents_bp.route("/documents/applications/my", methods=["GET"])
@login_required
def list_my_applications():
    """Oturum açmış kullanıcının belge doğrulama başvurularını PII sızdırmadan döndürür."""
    apps = (
        VerificationApplication.query.filter_by(user_id=g.current_user.id)
        .order_by(VerificationApplication.created_at.desc())
        .all()
    )
    return jsonify({"applications": [a.to_user_dict() for a in apps]}), 200


@documents_bp.route("/admin/document-applications", methods=["GET"])
@login_required
@admin_required
def list_admin_document_applications():
    """Yönetici için belge tanıma & tutarlılık başvuru kuyruğunu listeler."""
    status_filter = (request.args.get("official_status") or "pending_manual_review").strip()
    query = VerificationApplication.query
    if status_filter != "all":
        allowed = ("pending_manual_review",) + VALID_RESULTS
        if status_filter not in allowed:
            return jsonify({"error": "Geçersiz durum filtresi."}), 400
        query = query.filter(VerificationApplication.official_verification_status == status_filter)

    apps = query.order_by(VerificationApplication.verification_submitted_at.asc()).all()
    return (
        jsonify(
            {
                "applications": [a.to_admin_dict() for a in apps],
                "manual_verification_notice": (
                    "Otomatik belge tanıma ve tutarlılık kontrolü resmî doğrulama değildir. "
                    "Resmî rapor doğrulaması yalnızca yetkili yönetici tarafından manuel yapılır."
                ),
            }
        ),
        200,
    )


@documents_bp.route("/admin/document-applications/<int:application_id>/reference", methods=["POST"])
@login_required
@admin_required
def admin_view_reference(application_id):
    """e-Devlet'te sorgulanacak barkodu ve T.C. kimlik numarasını gösterir; her görüntüleme kayda geçer."""
    application = db.session.get(VerificationApplication, application_id)
    if not application:
        return jsonify({"error": "Başvuru bulunamadı."}), 404
    reference = decrypt_extracted_fields(application.report_reference_encrypted)
    if not reference:
        return jsonify({"error": "Bu başvurunun barkod bilgisi yok veya silinmiş."}), 410
    record_audit_log(
        actor_user_id=g.current_user.id,
        actor_role=g.current_user.role,
        action="report_reference_viewed",
        listing_id=application.listing_id,
        details=f"Barkod bilgisi görüntülendi (başvuru #{application.id}).",
    )
    db.session.commit()
    response = jsonify(
        {"barcode": reference["barcode"], "tc_no": reference["tc_no"], "account_name": application.user.name}
    )
    response.headers["Cache-Control"] = "no-store"
    return response, 200


def _serve_admin_document(application_id: int, doc_id: int, as_attachment: bool):
    doc = UploadedDocument.query.filter_by(id=doc_id, application_id=application_id).first()
    if not doc:
        return jsonify({"error": "Belge kaydı bulunamadı."}), 404

    try:
        raw_bytes = _read_encrypted_document_bytes(doc)
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 410
    except (RuntimeError, ValueError):
        return jsonify({"error": "Belge dosyası okunamadı."}), 500

    action = "document_downloaded" if as_attachment else "document_viewed"
    try:
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action=action,
            listing_id=doc.application.listing_id if doc.application else None,
            details=sanitize_log_text(
                f"Yönetici belgeyi erişti (başvuru #{application_id}, doc #{doc.id}, slot={doc.slot})."
            ),
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Denetim kaydı oluşturulamadı."}), 500

    ext = ".pdf" if doc.mime_type == "application/pdf" else (".png" if doc.mime_type == "image/png" else ".jpg")
    disposition = "attachment" if as_attachment else "inline"
    return Response(
        raw_bytes,
        status=200,
        mimetype=doc.mime_type,
        headers={
            "Content-Disposition": f'{disposition}; filename="belge-{doc.id}-{doc.slot}{ext}"',
            "Cache-Control": "no-store, private",
            "X-Content-Type-Options": "nosniff",
        },
    )


@documents_bp.route(
    "/admin/document-applications/<int:application_id>/documents/<int:doc_id>/view",
    methods=["GET"],
)
@login_required
@admin_required
def admin_view_document(application_id, doc_id):
    return _serve_admin_document(application_id, doc_id, as_attachment=False)


@documents_bp.route(
    "/admin/document-applications/<int:application_id>/documents/<int:doc_id>/download",
    methods=["GET"],
)
@login_required
@admin_required
def admin_download_document(application_id, doc_id):
    return _serve_admin_document(application_id, doc_id, as_attachment=True)


@documents_bp.route("/admin/document-applications/<int:application_id>/review", methods=["POST"])
@login_required
@admin_required
def admin_review_document_application(application_id):
    """
    Yetkili vakıf yöneticisinin manuel resmî inceleme kararını kaydeder.
    Belge tanıma/tutarlılık sonucu ile resmî doğrulama kararını birbirinden ayrı tutar.
    """
    application = db.session.get(VerificationApplication, application_id)
    if not application:
        return jsonify({"error": "Belge doğrulama başvurusu bulunamadı."}), 404

    data = get_json_dict()
    result = clean_text(data.get("result"))
    verification_method = clean_text(data.get("verification_method"))
    reference_note = clean_text(data.get("reference_note")) or None
    public_reason = clean_text(data.get("public_reason"))

    if result not in VALID_RESULTS:
        return (
            jsonify(
                {
                    "error": "Geçersiz inceleme sonucu. 'verified', 'unverified' veya 'insufficient_document' olmalıdır."
                }
            ),
            400,
        )
    if not verification_method:
        return jsonify({"error": "Doğrulama yöntemi zorunludur."}), 400

    if result == "verified" and not application.has_evidence:
        return jsonify({"error": "Barkodu veya raporu olmayan bir başvuru doğrulanamaz."}), 400

    tc_no = None
    if result == "verified":
        if application.verification_channel == "barcode":
            reference = decrypt_extracted_fields(application.report_reference_encrypted)
            tc_no = reference["tc_no"] if reference else None
        else:
            report_doc = application.latest_documents_by_slot().get("disability_report")
            if report_doc is not None and report_doc.file_deleted_at is None:
                # Dosyadan okunan metne güvenilmez (PDF'e görünmez metin eklenebilir); numarayı yönetici girer
                tc_no = clean_text(data.get("tc_no"))
                if not validate_tc_kimlik_no(tc_no)[0]:
                    return jsonify({"error": "Raporda yazan 11 haneli T.C. kimlik numarasını girin."}), 400
        if not tc_no:
            return jsonify({
                "error": "Bu başvurunun barkodu veya dosyası silinmiş. Kullanıcının yeniden başvurması gerekiyor."
            }), 409

    valid_until = None
    raw_valid_until = clean_text(data.get("report_valid_until"))
    if result == "verified" and raw_valid_until:
        try:
            valid_until = date.fromisoformat(raw_valid_until)
        except ValueError:
            return jsonify({"error": "Raporun geçerlilik tarihi YYYY-AA-GG biçiminde olmalıdır."}), 400
        if valid_until < turkey_date():
            return jsonify({"error": "Süresi geçmiş bir rapor doğrulanamaz."}), 400

    try:
        reviewed_at = _parse_review_date(data.get("verified_at"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    try:
        if result == "verified":
            claim_identity(application.user, tc_no)
        needs = _covered_needs(application, "pending_verification")
        application.official_verification_status = result
        application.verification_reviewed_at = reviewed_at
        application.verification_reviewer_id = g.current_user.id
        application.review_method = verification_method[:100]
        application.review_reference_note = reference_note[:500] if reference_note else None

        if result == "verified":
            application.disability_report_status = "officially_verified"
            application.donation_eligibility_status = "eligible"
            application.user_message = "Başvurunuz yetkili yönetici tarafından manuel inceleme ile onaylandı."
            application.user.is_verified = True
            # Boşsa rapor süreklidir; tarih geçince onay kendiliğinden düşer
            application.user.report_expiry_date = valid_until
            for need in needs:
                need.approval_status = "approved"
                need.rejection_reason = None
        elif result == "unverified":
            application.disability_report_status = "officially_rejected"
            application.donation_eligibility_status = "rejected"
            safe_reason = public_reason or "Raporunuz doğrulanamadı."
            application.user_message = safe_reason[:500]
            for need in needs:
                need.approval_status = "rejected"
                need.rejection_reason = application.user_message
        else:
            application.disability_report_status = "insufficient_document"
            application.donation_eligibility_status = "insufficient_document"
            application.user_message = (
                "Verdiğiniz bilgi veya belge yeterli olmadı. Barkodunuzu kontrol edip yeniden başvurun."
            )
            for need in needs:
                need.approval_status = "insufficient_document"
                need.rejection_reason = application.user_message

        # Başka geçerli bir manuel onayı kalmayan kullanıcının onaylı durumu kaldırılır
        if result != "verified" and not user_has_active_verification(application.user_id):
            application.user.is_verified = False

        _sync_application_and_user_statuses(application)

        notify(application.user_id, 'application_decided', {
            'verified': "Rapor başvurunuz onaylandı. Artık ihtiyaç ilanınız yayınlanır ve bağış talep edebilirsiniz.",
            'unverified': f"Rapor başvurunuz onaylanmadı: {application.user_message}",
        }.get(result, f"Rapor başvurunuz sonuçlandı: {application.user_message}"))

        # Karar verildi: barkod, T.C. kimlik numarası ve rapor dosyası artık gerekli değil
        filenames_to_delete = discard_application_evidence(application)

        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="document_application_reviewed",
            listing_id=application.listing_id,
            details=sanitize_log_text(
                f"Manuel inceleme kararı kaydedildi (başvuru #{application.id}, "
                f"sonuç={RESULT_LABELS_TR[result]}, yöntem={verification_method[:80]})."
            ),
        )
        db.session.commit()
    except IdentityAlreadyUsed as exc:
        db.session.rollback()
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="duplicate_identity_blocked",
            details=f"Başvuru #{application_id}: kimlik numarası #{exc.user_id} hesabında kullanılmış.",
        )
        db.session.commit()
        return jsonify({"error": identity_conflict_message(exc.user_id)}), 409
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": identity_conflict_message()}), 409
    except Exception:
        db.session.rollback()
        return jsonify({"error": "İnceleme kararı kaydedilirken bir sunucu hatası oluştu."}), 500

    for storage_filename in filenames_to_delete:
        try:
            delete_stored_file(storage_filename)
        except OSError:
            current_app.logger.exception("Karar sonrası rapor dosyası silinemedi: %s", storage_filename)

    return (
        jsonify(
            {
                "message": "Manuel inceleme kararı başarıyla kaydedildi.",
                "is_manual_process": True,
                "application": application.to_admin_dict(),
            }
        ),
        200,
    )
