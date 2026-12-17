import os
import random
import uuid
from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy.orm import joinedload
from werkzeug.utils import secure_filename

from app import db
from app.models.listing import Listing
from app.models.report import AuditLog, ConsentRecord, HealthReport, ManualVerificationRecord
from app.models.user import User
from app.security import admin_required, get_current_user, login_required
from app.services.masking import mask_name
from app.services.report_service import (
    delete_stored_file,
    get_latest_verified_record_for_user,
    has_verified_record_for_listing,
    record_audit_log,
)

listings_bp = Blueprint('listings', __name__, url_prefix='/listings')

ALLOWED_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}


def _get_listing_upload_dir():
    """Kullanıcı yüklemesi ilan görsellerinin kaydedildiği dizini döndürür."""
    configured = current_app.config.get('LISTING_UPLOAD_DIR')
    if configured:
        return os.path.abspath(configured)
    return os.path.abspath(os.path.join(current_app.root_path, 'static', 'uploads', 'listings'))


def _validate_image_magic_bytes(raw_bytes, ext):
    """Yüklenen görselin boş olmadığını ve uzantıyla uyumlu magic-bytes başlığına sahip olduğunu doğrular."""
    if not raw_bytes:
        return False
    if ext == '.png':
        return raw_bytes.startswith(b'\x89PNG\r\n\x1a\n')
    if ext in ('.jpg', '.jpeg'):
        return raw_bytes.startswith(b'\xff\xd8\xff')
    if ext == '.webp':
        return len(raw_bytes) >= 12 and raw_bytes[:4] == b'RIFF' and raw_bytes[8:12] == b'WEBP'
    return False


def _delete_uploaded_listing_image(image_url):
    """Yalnızca uploads/listings/ altındaki kullanıcı yüklemesi görselleri güvenli şekilde diskten siler."""
    if not image_url or not isinstance(image_url, str):
        return False
    normalized = image_url.replace('\\', '/').lstrip('/')
    prefix = 'uploads/listings/'
    if not normalized.startswith(prefix):
        return False
    filename = normalized[len(prefix):]
    if not filename or '/' in filename or os.path.basename(filename) != filename:
        return False

    upload_folder = _get_listing_upload_dir()
    target_path = os.path.abspath(os.path.join(upload_folder, filename))
    try:
        if os.path.commonpath([upload_folder, target_path]) != upload_folder:
            return False
    except ValueError:
        return False

    if os.path.isfile(target_path):
        try:
            os.remove(target_path)
            return True
        except OSError:
            return False
    return False


def _serialize_listing(listing, current_user):
    is_owner = bool(current_user and current_user.id == listing.created_by)
    is_matched = bool(current_user and current_user.id == listing.matched_donor_id)
    is_admin = bool(current_user and current_user.role == 'admin')
    can_view_identity = is_owner or is_matched or is_admin
    can_view_health_detail = is_owner or is_admin

    ldict = listing.to_dict(
        include_contact=can_view_identity,
        include_moderation=can_view_health_detail,
    )
    raw_creator_name = listing.creator.name if listing.creator else "Bilinmeyen Kullanıcı"
    ldict['creator_name'] = raw_creator_name if can_view_identity else mask_name(raw_creator_name)
    ldict['creator_is_verified'] = listing.creator.is_verified if listing.creator else False
    # KVKK Madde 6: Özel nitelikli sağlık verisi (oran ve tanı grubu) genel akışta ifşa edilmez
    ldict['creator_percentage'] = (
        listing.creator.disability_percentage
        if (listing.creator and can_view_health_detail)
        else None
    )
    ldict['creator_group'] = (
        listing.creator.disability_group
        if (listing.creator and can_view_health_detail)
        else None
    )
    if listing.matched_donor:
        ldict['matched_donor_name'] = (
            listing.matched_donor.name
            if can_view_identity
            else mask_name(listing.matched_donor.name)
        )
    else:
        ldict['matched_donor_name'] = None
    return ldict


# --- API (JSON) UÇ NOKTALARI ---


@listings_bp.route('', methods=['GET'])
def get_listings():
    """İlanları listeler; iletişim bilgilerini yalnızca ilgili taraflara ve yöneticiye döndürür."""
    current_user = get_current_user()
    listings = (
        Listing.query.options(
            joinedload(Listing.creator),
            joinedload(Listing.matched_donor),
        )
        .all()
    )

    result = []
    for listing in listings:
        if listing.listing_type == 'need' and listing.approval_status != 'approved':
            is_owner = bool(current_user and current_user.id == listing.created_by)
            is_admin = bool(current_user and current_user.role == 'admin')
            if not (is_owner or is_admin):
                continue
        result.append(_serialize_listing(listing, current_user))
    return jsonify(result), 200


@listings_bp.route('', methods=['POST'])
@login_required
def create_listing():
    """Yeni bir ilan oluşturur. İhtiyaç ilanları rapor doğrulaması tamamlanana kadar beklemeye alınır."""
    if request.is_json:
        data = request.get_json(silent=True) or {}
    else:
        data = request.form

    title = (data.get('title') or '').strip()
    description = (data.get('description') or '').strip()
    category = (data.get('category') or '').strip()
    listing_type = (data.get('listing_type') or 'donation').strip()
    city = (data.get('city') or '').strip() or None
    district = (data.get('district') or '').strip() or None
    contact_phone = (data.get('contact_phone') or '').strip() or None
    contact_address = (data.get('contact_address') or '').strip() or None

    if not title or not description or not category:
        return jsonify({"error": "Eksik parametre. 'title', 'description' ve 'category' zorunludur."}), 400

    user = g.current_user

    if listing_type == 'need':
        contact_phone = contact_phone or user.phone
        contact_address = contact_address or user.address
        # Kullanıcının profilinde telefon/adres eksikse ilk ilanda otomatik kaydet
        if contact_phone and not user.phone:
            user.phone = contact_phone[:20]
        if contact_address and not user.address:
            user.address = contact_address

    if contact_phone:
        contact_phone = contact_phone[:20]

    if listing_type == 'donation':
        if user.role != 'donor':
            return jsonify({"error": "Sadece bağışçılar 'Bağış' ilanı oluşturabilir."}), 403
        initial_approval_status = 'approved'
    elif listing_type == 'need':
        if user.role != 'disabled':
            return jsonify({"error": "Sadece engelli bireyler 'İhtiyaç' ilanı oluşturabilir."}), 403
        initial_approval_status = 'pending_verification'
    else:
        return jsonify({"error": "Geçersiz ilan türü."}), 400

    image_url = None
    if 'image' in request.files:
        file = request.files['image']
        if file and file.filename != '':
            filename = secure_filename(file.filename)
            _, ext = os.path.splitext(filename.lower())
            if ext not in ALLOWED_IMAGE_EXTENSIONS:
                return jsonify({"error": "Yalnızca PNG, JPG, JPEG veya WEBP görselleri kabul edilir."}), 400

            file.stream.seek(0)
            raw_image_bytes = file.stream.read()
            if not _validate_image_magic_bytes(raw_image_bytes, ext):
                return (
                    jsonify(
                        {
                            "error": (
                                "Geçersiz veya bozuk görsel dosyası. "
                                "Yalnızca geçerli PNG, JPG, JPEG veya WEBP görselleri kabul edilir."
                            )
                        }
                    ),
                    400,
                )

            unique_filename = f"{uuid.uuid4().hex}_{filename}"
            upload_folder = _get_listing_upload_dir()
            os.makedirs(upload_folder, exist_ok=True)

            file_path = os.path.join(upload_folder, unique_filename)
            with open(file_path, 'wb') as img_handle:
                img_handle.write(raw_image_bytes)
            image_url = f"uploads/listings/{unique_filename}"

    try:
        new_listing = Listing(
            title=title,
            description=description,
            category=category,
            status='open',
            approval_status=initial_approval_status,
            listing_type=listing_type,
            city=city,
            district=district,
            contact_phone=contact_phone,
            contact_address=contact_address,
            created_by=user.id,
            image_url=image_url,
        )
        db.session.add(new_listing)
        db.session.commit()

        return (
            jsonify(
                {
                    "message": (
                        "İlan başarıyla oluşturuldu."
                        if initial_approval_status == 'approved'
                        else "İhtiyaç ilanınız oluşturuldu. Yayınlanması için sağlık raporunuzu yükleyip yönetici onayını bekleyiniz."
                    ),
                    "listing": _serialize_listing(new_listing, user),
                }
            ),
            201,
        )
    except Exception:
        db.session.rollback()
        if image_url:
            _delete_uploaded_listing_image(image_url)
        return jsonify({"error": "İlan oluşturulurken bir sunucu hatası oluştu."}), 500


@listings_bp.route('/admin/data', methods=['GET'])
@login_required
@admin_required
def get_admin_data():
    """Admin dashboard için tüm kullanıcıları, ilanları ve istatistikleri döndürür."""
    users = User.query.all()
    listings = (
        Listing.query.options(
            joinedload(Listing.creator),
            joinedload(Listing.matched_donor),
        )
        .all()
    )

    users_data = [u.to_dict() for u in users]
    listings_data = [_serialize_listing(l, g.current_user) for l in listings]

    stats = {
        "total_users": len(users),
        "total_disabled": sum(1 for u in users if u.role == 'disabled'),
        "total_donors": sum(1 for u in users if u.role == 'donor'),
        "total_listings": len(listings),
        "matched_listings": sum(1 for l in listings if l.status == 'matched'),
        "open_listings": sum(1 for l in listings if l.status == 'open'),
    }

    return jsonify({"stats": stats, "users": users_data, "listings": listings_data}), 200


@listings_bp.route('/admin/users/<int:user_id>', methods=['DELETE'])
@login_required
@admin_required
def admin_delete_user(user_id):
    """Admin yetkisiyle yönetici olmayan bir kullanıcıyı FK sırasına uygun ve dosya temizliğiyle siler."""
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({"error": "Kullanıcı bulunamadı."}), 404
    if user.role == 'admin':
        return jsonify({"error": "Yönetici hesapları silinemez."}), 403

    deleted_user_id = user.id
    deleted_user_role = user.role
    user_reports = HealthReport.query.filter_by(user_id=deleted_user_id).all()
    storage_filenames = [r.storage_filename for r in user_reports if r.storage_filename]
    report_ids = [r.id for r in user_reports]

    user_listings = Listing.query.filter_by(created_by=deleted_user_id).all()
    listing_ids = [l.id for l in user_listings]
    listing_image_urls = [l.image_url for l in user_listings if l.image_url]

    try:
        if report_ids:
            AuditLog.query.filter(AuditLog.report_id.in_(report_ids)).update(
                {AuditLog.report_id: None}, synchronize_session=False
            )
        if listing_ids:
            AuditLog.query.filter(AuditLog.listing_id.in_(listing_ids)).update(
                {AuditLog.listing_id: None}, synchronize_session=False
            )
        AuditLog.query.filter_by(actor_user_id=deleted_user_id).update(
            {AuditLog.actor_user_id: None}, synchronize_session=False
        )
        ManualVerificationRecord.query.filter_by(admin_user_id=deleted_user_id).update(
            {ManualVerificationRecord.admin_user_id: None}, synchronize_session=False
        )

        # ON DELETE RESTRICT (health_reports.consent_record_id) nedeniyle önce raporlar ve doğrulamalar silinir
        for report in user_reports:
            db.session.delete(report)
        db.session.flush()

        for consent in ConsentRecord.query.filter_by(user_id=deleted_user_id).all():
            db.session.delete(consent)
        db.session.flush()

        db.session.delete(user)
        db.session.flush()

        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action='user_deleted',
            details=f"Kullanıcı #{deleted_user_id} ({deleted_user_role}) yönetici tarafından silindi.",
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Kullanıcı silinirken hata oluştu."}), 500

    for storage_filename in storage_filenames:
        delete_stored_file(storage_filename)
    for image_url in listing_image_urls:
        _delete_uploaded_listing_image(image_url)

    return jsonify({"message": "Kullanıcı başarıyla silindi."}), 200


@listings_bp.route('/admin/users/<int:user_id>/verify', methods=['POST'])
@login_required
@admin_required
def admin_verify_user(user_id):
    """En güncel manuel doğrulama kararı 'verified' olan kullanıcıyı onaylar."""
    user = db.session.get(User, user_id)
    if not user:
        return jsonify({"error": "Kullanıcı bulunamadı."}), 404

    verified_record = get_latest_verified_record_for_user(user.id)
    if not verified_record:
        return (
            jsonify(
                {
                    "error": (
                        "Doğrulanmış bir manuel rapor kaydı olmadan kullanıcı onaylanamaz."
                    )
                }
            ),
            400,
        )

    try:
        user.is_verified = True
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action='user_verified',
            report_id=verified_record.report_id,
            details=f"Kullanıcı #{user.id} manuel doğrulama kaydına dayanarak onaylandı.",
        )
        db.session.commit()
        return jsonify({"message": "Kullanıcı başarıyla onaylandı."}), 200
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Kullanıcı onaylanırken hata oluştu."}), 500


@listings_bp.route('/admin/listings/<int:listing_id>/approve', methods=['POST'])
@login_required
@admin_required
def admin_approve_listing(listing_id):
    """Doğrulanmış bir manuel rapor kaydı olmadan ilanı onaylamaz."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404

    if not has_verified_record_for_listing(listing.id):
        return jsonify({"error": "Doğrulama kaydı olmadan ilan onaylanamaz."}), 400

    try:
        listing.approval_status = 'approved'
        listing.rejection_reason = None
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action='listing_approved',
            listing_id=listing.id,
            details="İlan manuel doğrulama kaydına istinaden onaylandı.",
        )
        db.session.commit()
        return jsonify({"message": "İlan başarıyla onaylandı.", "listing": _serialize_listing(listing, g.current_user)}), 200
    except Exception:
        db.session.rollback()
        return jsonify({"error": "İlan onaylanırken hata oluştu."}), 500


@listings_bp.route('/admin/listings/<int:listing_id>/reset', methods=['POST'])
@login_required
@admin_required
def admin_reset_listing(listing_id):
    """Admin yetkisiyle bir ilanın eşleşmesini bozar ve tekrar 'open' hale getirir."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404

    try:
        listing.status = 'open'
        listing.matched_donor_id = None

        if listing.listing_type == 'donation':
            listing.claimer_name = None
            listing.claimer_phone = None
            listing.claimer_address = None

        db.session.commit()
        return jsonify({"message": "Eşleşme başarıyla bozuldu ve ilan tekrar açıldı."}), 200
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Eşleşme sıfırlanırken hata oluştu."}), 500


@listings_bp.route('/admin/listings/<int:listing_id>', methods=['DELETE'])
@login_required
@admin_required
def admin_delete_listing(listing_id):
    """Admin yetkisiyle sistemdeki herhangi bir ilanı kalıcı olarak siler."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404

    image_url = listing.image_url
    try:
        db.session.delete(listing)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "İlan silinirken hata oluştu."}), 500

    _delete_uploaded_listing_image(image_url)
    return jsonify({"message": "İlan sistemden tamamen kaldırıldı."}), 200


@listings_bp.route('/<int:listing_id>/match', methods=['POST'])
@login_required
def match_listing(listing_id):
    """Oturum açmış kullanıcı ile uygun ilanı atomik olarak eşleştirir."""
    data = request.get_json(silent=True) or {}
    claimer_name = str(data.get('claimer_name') or '').strip()
    claimer_phone = str(data.get('claimer_phone') or '').strip()
    claimer_address = str(data.get('claimer_address') or '').strip()

    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404

    if listing.status != 'open':
        return jsonify({"error": "Bu ilan zaten üstlenilmiş veya kapatılmış."}), 400

    actor = g.current_user
    if listing.created_by == actor.id:
        return jsonify({"error": "Kendi oluşturduğunuz ilanı talep edemez veya üstlenemezsiniz."}), 400

    if listing.listing_type == 'donation':
        if actor.role != 'disabled':
            return jsonify({"error": "Bu bağış ilanını sadece engelli bireyler talep edebilir."}), 403
        if not actor.is_verified:
            return (
                jsonify(
                    {
                        "error": (
                            "Bağış ilanlarını talep edebilmek için önce sağlık raporunuzun "
                            "yönetici tarafından doğrulanması gerekir."
                        )
                    }
                ),
                403,
            )
        if not claimer_name or not claimer_phone or not claimer_address:
            return (
                jsonify(
                    {
                        "error": (
                            "Bağış talebi için ad soyad, telefon ve teslimat adresi zorunludur."
                        )
                    }
                ),
                400,
            )
        claimer_name = claimer_name[:150]
        claimer_phone = claimer_phone[:20]
    elif listing.listing_type == 'need':
        if actor.role != 'donor':
            return jsonify({"error": "Bu ihtiyaç ilanını sadece bağışçılar (donörler) üstlenebilir."}), 403
        if listing.approval_status != 'approved':
            return jsonify({"error": "Onaylanmamış ihtiyaç ilanları üstlenilemez."}), 400

    try:
        update_values = {
            'matched_donor_id': actor.id,
            'status': 'matched',
        }
        if listing.listing_type == 'donation':
            update_values.update(
                {
                    'claimer_name': claimer_name,
                    'claimer_phone': claimer_phone,
                    'claimer_address': claimer_address,
                }
            )

        update_query = Listing.query.filter_by(id=listing_id, status='open')
        if listing.listing_type == 'need':
            update_query = update_query.filter_by(approval_status='approved')

        updated_rows = update_query.update(update_values, synchronize_session=False)
        if updated_rows == 0:
            db.session.rollback()
            return jsonify({"error": "Bu ilan zaten üstlenilmiş veya kapatılmış."}), 400

        db.session.commit()
        db.session.refresh(listing)

        msg = (
            "İlan başarıyla adınıza rezerve edildi."
            if listing.listing_type == 'donation'
            else "İhtiyaç ilanını başarıyla üstlendiniz, dayanışmanız için teşekkür ederiz."
        )
        return (
            jsonify(
                {
                    "message": msg,
                    "cargo_code": f"PTT-UMT-{random.randint(1000, 9999)}",
                    "listing": _serialize_listing(listing, actor),
                }
            ),
            200,
        )
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Eşleşme sırasında bir sunucu hatası oluştu."}), 500


@listings_bp.route('/<int:listing_id>/cancel', methods=['POST'])
@login_required
def cancel_match(listing_id):
    """Bir ilandaki eşleşmeyi (talebi/üstlenmeyi) iptal eder."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404

    if listing.status != 'matched':
        return jsonify({"error": "İptal edilebilecek bir eşleşme bulunmuyor."}), 400

    if listing.matched_donor_id != g.current_user.id:
        return jsonify({"error": "Sadece eşleşen kişi iptal edebilir."}), 403

    try:
        listing.matched_donor_id = None
        listing.status = 'open'

        if listing.listing_type == 'donation':
            listing.claimer_name = None
            listing.claimer_phone = None
            listing.claimer_address = None

        db.session.commit()
        return jsonify({"message": "İptal işlemi başarıyla gerçekleştirildi, ilan tekrar açıldı."}), 200
    except Exception:
        db.session.rollback()
        return jsonify({"error": "İptal işlemi sırasında hata oluştu."}), 500


@listings_bp.route('/<int:listing_id>/close', methods=['POST'])
@login_required
def close_listing(listing_id):
    """Eşleşmiş bir ilanın teslimatının tamamlandığını işaretler ve durumu 'closed' yapar."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404

    if listing.status != 'matched':
        return jsonify({"error": "Yalnızca eşleşmiş durumdaki ilanlar tamamlandı olarak işaretlenebilir."}), 400

    actor = g.current_user
    if actor.role != 'admin' and actor.id not in (listing.created_by, listing.matched_donor_id):
        return jsonify({"error": "Bu ilanı tamamlama yetkiniz bulunmuyor."}), 403

    try:
        listing.status = 'closed'
        db.session.commit()
        return jsonify({
            "message": "Dayanışma tamamlandı olarak işaretlendi. Katkınız için teşekkür ederiz!",
            "listing": _serialize_listing(listing, actor),
        }), 200
    except Exception:
        db.session.rollback()
        return jsonify({"error": "İlan kapatılırken bir hata oluştu."}), 500


@listings_bp.route('/<int:listing_id>', methods=['DELETE'])
@login_required
def delete_listing(listing_id):
    """Kullanıcının kendi oluşturduğu ilanı silmesini sağlar."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404

    if listing.created_by != g.current_user.id:
        return jsonify({"error": "Sadece ilanı oluşturan kişi silebilir."}), 403

    image_url = listing.image_url
    try:
        db.session.delete(listing)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "İlan silinirken hata oluştu."}), 500

    _delete_uploaded_listing_image(image_url)
    return jsonify({"message": "İlan başarıyla kaldırıldı."}), 200
