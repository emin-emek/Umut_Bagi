from datetime import datetime, timezone
from datetime import timedelta
from flask import Blueprint, Response, current_app, g, jsonify, request
from werkzeug.exceptions import RequestEntityTooLarge

from app import db
from app.models.listing import Listing
from app.models.report import AuditLog, ConsentRecord, HealthReport, ManualVerificationRecord
from app.security import admin_required, clean_text, get_json_dict, login_required
from app.services.report_service import (
    KVKK_CONSENT_TEXT,
    KVKK_CONSENT_VERSION,
    RESULT_LABELS_TR,
    VALID_RESULTS,
    delete_stored_file,
    get_consent_text_hash,
    read_decrypted_report,
    record_audit_log,
    save_encrypted_report,
    user_has_active_verification,
    utc_now,
    validate_pdf_upload,
)

reports_bp = Blueprint("reports", __name__)


def _parse_verified_at(raw_value):
    if not raw_value:
        return utc_now()
    try:
        parsed = datetime.fromisoformat(str(raw_value).strip())
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed
    except ValueError as exc:
        raise ValueError("Geçersiz doğrulama tarihi formatı. ISO tarih kullanın (YYYY-MM-DD).") from exc


@reports_bp.route("/reports/consent-text", methods=["GET"])
def get_consent_text():
    """Rapor yükleme öncesi gösterilecek KVKK açık rıza metnini döndürür."""
    return (
        jsonify(
            {
                "version": KVKK_CONSENT_VERSION,
                "text": KVKK_CONSENT_TEXT,
                "retention_days": int(current_app.config.get("REPORT_RETENTION_DAYS", 30)),
            }
        ),
        200,
    )


@reports_bp.route("/reports/upload", methods=["POST"])
@login_required
def upload_report():
    """
    Engelli bireyin sağlık kurulu raporunu açık rıza onayı ve PDF doğrulaması ile alır,
    Fernet ile şifreleyerek yalnızca admin erişimli dizine kaydeder.
    Hiçbir dış servise veya yapay zekâ modeline gönderilmez.
    """
    if g.current_user.role != "disabled":
        return jsonify({"error": "Yalnızca ihtiyaç sahibi kullanıcılar sağlık raporu yükleyebilir."}), 403

    consent_accepted = (request.form.get("consent_accepted") or "").strip().lower()
    if consent_accepted not in ("true", "1", "on", "yes"):
        return jsonify({"error": "KVKK açık rıza onay kutusu işaretlenmeden rapor yüklenemez."}), 400

    if "report" not in request.files:
        return jsonify({"error": "Lütfen bir rapor dosyası (PDF) yükleyin."}), 400

    try:
        raw_pdf_bytes = validate_pdf_upload(request.files["report"])
    except RequestEntityTooLarge:
        raise
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    listing = None
    raw_listing_id = (request.form.get("listing_id") or "").strip()
    if raw_listing_id:
        try:
            listing_id_int = int(raw_listing_id)
        except ValueError:
            return jsonify({"error": "Geçersiz ilan kimliği."}), 400

        listing = db.session.get(Listing, listing_id_int)
        if not listing:
            return jsonify({"error": "İlişkili ilan bulunamadı."}), 404
        if listing.created_by != g.current_user.id:
            return jsonify({"error": "Yalnızca kendi ilanınız için rapor yükleyebilirsiniz."}), 403
        if listing.listing_type != "need":
            return jsonify({"error": "Sağlık raporu yalnızca ihtiyaç ilanlarına bağlanabilir."}), 400

    try:
        storage_filename = save_encrypted_report(raw_pdf_bytes)
    except RuntimeError:
        return jsonify({"error": "Rapor depolama yapılandırması hazır değil."}), 500

    now = utc_now()
    retention_days = int(current_app.config.get("REPORT_RETENTION_DAYS", 30))

    try:
        consent_record = ConsentRecord(
            user_id=g.current_user.id,
            consent_version=KVKK_CONSENT_VERSION,
            consent_text_hash=get_consent_text_hash(),
        )
        db.session.add(consent_record)
        db.session.flush()

        report = HealthReport(
            user_id=g.current_user.id,
            listing_id=listing.id if listing else None,
            consent_record_id=consent_record.id,
            storage_filename=storage_filename,
            file_size_bytes=len(raw_pdf_bytes),
            status="pending",
            uploaded_at=now,
            retention_expires_at=now + timedelta(days=retention_days),
            user_notice=(
                "Raporunuz incelemeye alındı. Yönetici tarafından manuel inceleme "
                "tamamlandığında bilgilendirileceksiniz."
            ),
        )
        db.session.add(report)
        db.session.flush()

        # Üstlenilmiş/tamamlanmış ilanın onayı geri alınmaz; eşleşen bağışçı ilana erişimini kaybetmemelidir
        if listing and listing.status == "open":
            listing.approval_status = "pending_verification"
            listing.rejection_reason = None

        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="report_uploaded",
            report_id=report.id,
            listing_id=report.listing_id,
            details="Şifreli PDF raporu açık rıza onayı ile inceleme kuyruğuna eklendi.",
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        delete_stored_file(storage_filename)
        return jsonify({"error": "Rapor kaydedilirken bir sunucu hatası oluştu."}), 500

    return (
        jsonify(
            {
                "message": "Raporunuz incelemeye alındı.",
                "report": report.to_user_dict(),
            }
        ),
        201,
    )


@reports_bp.route("/reports/my", methods=["GET"])
@login_required
def list_my_reports():
    """Oturum açmış kullanıcının kendi rapor başvuru durumlarını döndürür."""
    reports = (
        HealthReport.query.filter_by(user_id=g.current_user.id)
        .order_by(HealthReport.uploaded_at.desc())
        .all()
    )
    return jsonify({"reports": [r.to_user_dict() for r in reports]}), 200


@reports_bp.route("/admin/reports", methods=["GET"])
@login_required
@admin_required
def list_admin_reports():
    """Bekleyen veya tüm sağlık raporlarını asgari alanlarla admin kuyruğunda listeler."""
    status_filter = (request.args.get("status") or "pending").strip()
    query = HealthReport.query

    if status_filter != "all":
        allowed_statuses = ("pending",) + VALID_RESULTS
        if status_filter not in allowed_statuses:
            return jsonify({"error": "Geçersiz rapor durum filtresi."}), 400
        query = query.filter(HealthReport.status == status_filter)

    reports = query.order_by(HealthReport.uploaded_at.asc()).all()
    return (
        jsonify(
            {
                "reports": [r.to_admin_queue_dict() for r in reports],
                "manual_verification_notice": (
                    "Bu doğrulama adımı otomatik yapılmaz; erapor.saglik.gov.tr veya resmi belge "
                    "kontrolü yalnızca yönetici tarafından manuel yapılır."
                ),
            }
        ),
        200,
    )


def _serve_admin_report_file(report_id, as_attachment):
    report = db.session.get(HealthReport, report_id)
    if not report:
        return jsonify({"error": "Rapor kaydı bulunamadı."}), 404

    try:
        pdf_bytes = read_decrypted_report(report)
    except FileNotFoundError as exc:
        return jsonify({"error": str(exc)}), 410
    except (RuntimeError, ValueError):
        return jsonify({"error": "Rapor dosyası okunamadı."}), 500

    action = "report_downloaded" if as_attachment else "report_viewed"
    action_label = "indirdi" if as_attachment else "görüntüledi"

    try:
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action=action,
            report_id=report.id,
            listing_id=report.listing_id,
            details=f"Yönetici raporu {action_label}.",
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Denetim kaydı oluşturulurken bir sunucu hatası oluştu."}), 500

    disposition = "attachment" if as_attachment else "inline"
    return Response(
        pdf_bytes,
        status=200,
        mimetype="application/pdf",
        headers={
            "Content-Disposition": f'{disposition}; filename="rapor-{report.id}.pdf"',
            "Cache-Control": "no-store, private",
            "X-Content-Type-Options": "nosniff",
        },
    )


@reports_bp.route("/admin/reports/<int:report_id>/view", methods=["GET"])
@login_required
@admin_required
def admin_view_report(report_id):
    """Yöneticinin raporu tarayıcı içinde görüntülemesini sağlar ve audit log oluşturur."""
    return _serve_admin_report_file(report_id, as_attachment=False)


@reports_bp.route("/admin/reports/<int:report_id>/download", methods=["GET"])
@login_required
@admin_required
def admin_download_report(report_id):
    """Yöneticinin raporu indirmesini sağlar ve audit log oluşturur."""
    return _serve_admin_report_file(report_id, as_attachment=True)


@reports_bp.route("/admin/reports/<int:report_id>/verify", methods=["POST"])
@login_required
@admin_required
def admin_record_verification(report_id):
    """
    Yöneticinin manuel doğrulama kararını kaydeder ve ilanın durumunu günceller.
    Şifreli dosya hemen silinmez; REPORT_RETENTION_DAYS sonrası zamanlanmış görevle silinir.
    """
    report = db.session.get(HealthReport, report_id)
    if not report:
        return jsonify({"error": "Rapor kaydı bulunamadı."}), 404

    data = get_json_dict()
    result = clean_text(data.get("result"))
    verification_method = clean_text(data.get("verification_method"))
    reference_note = clean_text(data.get("reference_note")) or None
    public_reason = clean_text(data.get("public_reason"))

    if result not in VALID_RESULTS:
        return (
            jsonify(
                {
                    "error": (
                        "Geçersiz doğrulama sonucu. Değer 'verified', 'unverified' veya "
                        "'insufficient_document' olmalıdır."
                    )
                }
            ),
            400,
        )

    if not verification_method:
        return jsonify({"error": "Doğrulama yöntemi zorunludur (örn. 'e-Rapor manuel sorgu')."}), 400

    try:
        verified_at = _parse_verified_at(data.get("verified_at"))
    except ValueError as exc:
        return jsonify({"error": str(exc)}), 400

    now = utc_now()
    retention_days = int(current_app.config.get("REPORT_RETENTION_DAYS", 30))

    try:
        verification_record = ManualVerificationRecord(
            report_id=report.id,
            admin_user_id=g.current_user.id,
            result=result,
            verification_method=verification_method[:100],
            reference_note=reference_note[:500] if reference_note else None,
            verified_at=verified_at,
            is_manual=True,
        )
        db.session.add(verification_record)

        report.status = result
        report.decided_at = now
        report.retention_expires_at = now + timedelta(days=retention_days)

        if result == "verified":
            report.user_notice = "Sağlık raporunuz manuel inceleme sonucunda onaylandı."
            report.user.is_verified = True
            report.user.report_expiry_date = None
            report.user.donation_eligibility_status = "eligible"
            if report.listing:
                report.listing.approval_status = "approved"
                report.listing.rejection_reason = None
        elif result == "unverified":
            safe_reason = public_reason or "Yüklenen belge doğrulama kriterlerini karşılamadı."
            report.user_notice = safe_reason[:500]
            if report.listing:
                report.listing.approval_status = "rejected"
                report.listing.rejection_reason = report.user_notice
            db.session.flush()
            if not user_has_active_verification(report.user_id):
                report.user.is_verified = False
                report.user.donation_eligibility_status = "rejected"
        else:
            report.user_notice = (
                "Yüklenen belge yetersiz bulundu; lütfen orijinal veya onaylı örnek belge yükleyin."
            )
            if report.listing:
                report.listing.approval_status = "insufficient_document"
                report.listing.rejection_reason = report.user_notice
            db.session.flush()
            if not user_has_active_verification(report.user_id):
                report.user.is_verified = False
                report.user.donation_eligibility_status = "insufficient_document"

        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action="report_decision_recorded",
            report_id=report.id,
            listing_id=report.listing_id,
            details=f"Manuel karar: {RESULT_LABELS_TR[result]} | Yöntem: {verification_method[:100]}",
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Doğrulama kararı kaydedilirken bir sunucu hatası oluştu."}), 500

    return (
        jsonify(
            {
                "message": "Manuel doğrulama kararı kaydedildi.",
                "is_manual_process": True,
                "manual_notice": "Bu adım otomatik değildir; yönetici tarafından manuel kaydedilmiştir.",
                "report": report.to_admin_queue_dict(),
                "verification": verification_record.to_dict(),
            }
        ),
        200,
    )


@reports_bp.route("/admin/audit-logs", methods=["GET"])
@login_required
@admin_required
def list_audit_logs():
    """Rapor erişim, karar ve silme denetim kayıtlarını döndürür."""
    query = AuditLog.query
    raw_report_id = (request.args.get("report_id") or "").strip()
    if raw_report_id:
        try:
            query = query.filter(AuditLog.report_id == int(raw_report_id))
        except ValueError:
            return jsonify({"error": "Geçersiz rapor kimliği."}), 400

    logs = query.order_by(AuditLog.created_at.desc()).limit(200).all()
    return jsonify({"logs": [entry.to_dict() for entry in logs]}), 200
