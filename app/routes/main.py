import os
import re
from datetime import date
from flask import Blueprint, current_app, g, jsonify, request
from sqlalchemy.orm import joinedload

from app import db
from app.models.listing import Listing
from app.models.report import AuditLog, ConsentRecord, HealthReport, ManualVerificationRecord
from app.models.user import User
from app.models.user_session import UserSession
from app.security import (
    admin_required,
    clean_text,
    get_current_user,
    get_json_dict,
    login_required,
    rate_limit,
)
from app.services.listing_images import random_filename, sanitize_image
from app.services.masking import mask_name
from app.services.matching import (
    check_suitability,
    find_suggestions,
    hold_ends_at,
    holding_need,
    open_donations,
    open_needs,
    refresh_offers,
)
from app.services.photo_assistant import PhotoServiceError, draft_from_photo
from app.services.report_service import (
    delete_stored_file,
    detach_listing_references,
    get_latest_verified_record_for_user,
    has_verified_application_for_user,
    has_verified_record_for_listing,
    record_audit_log,
    utc_now,
)

listings_bp = Blueprint('listings', __name__, url_prefix='/listings')

ALLOWED_IMAGE_EXTENSIONS = {'.png', '.jpg', '.jpeg', '.webp'}
MAX_LISTING_IMAGE_BYTES = 5 * 1024 * 1024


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


def _read_clean_image(file):
    """Yüklenen görseli denetleyip arındırır; (baytlar, uzantı, hata yanıtı) döndürür."""
    _, ext = os.path.splitext(file.filename.lower())
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return None, ext, (jsonify({"error": "Yalnızca PNG, JPG, JPEG veya WEBP görselleri kabul edilir."}), 400)
    file.stream.seek(0)
    raw_image_bytes = file.stream.read(MAX_LISTING_IMAGE_BYTES + 1)
    if len(raw_image_bytes) > MAX_LISTING_IMAGE_BYTES:
        return None, ext, (jsonify({"error": "İlan görseli en fazla 5 MB olabilir."}), 413)
    try:
        if not _validate_image_magic_bytes(raw_image_bytes, ext):
            raise ValueError("Dosya imzası uzantıyla uyuşmuyor.")
        return sanitize_image(raw_image_bytes, ext), ext, None
    except ValueError:
        return None, ext, (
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


def clean_existing_listing_images():
    """
    Eski sürümde olduğu gibi kaydedilmiş görselleri temizleyip rastgele adla yeniden yazar.
    Okunamayan dosyalar kaldırılır. (temizlenen, kaldırılan) sayılarını döndürür.
    """
    folder = _get_listing_upload_dir()
    cleaned = removed = 0
    for listing in Listing.query.filter(Listing.image_url.like('uploads/listings/%')).all():
        old_url = listing.image_url
        old_name = old_url[len('uploads/listings/'):]
        old_path = os.path.join(folder, old_name)
        if os.path.basename(old_name) != old_name or not os.path.isfile(old_path):
            continue
        ext = os.path.splitext(old_name.lower())[1]
        new_path = None
        try:
            if ext not in ALLOWED_IMAGE_EXTENSIONS:
                raise ValueError("Desteklenmeyen uzantı.")
            with open(old_path, 'rb') as handle:
                clean_bytes = sanitize_image(handle.read(), ext)
        except ValueError:
            listing.image_url = None
            removed += 1
        else:
            new_name = random_filename(ext)
            new_path = os.path.join(folder, new_name)
            with open(new_path, 'wb') as handle:
                handle.write(clean_bytes)
            listing.image_url = f'uploads/listings/{new_name}'
            cleaned += 1
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            if new_path:
                os.remove(new_path)
            raise
        _delete_uploaded_listing_image(old_url)
    return cleaned, removed


def _match_limit_error(actor, listing_type):
    """
    Tek hesabın ilanları topluca kilitlemesini önler; sınır aşıldıysa hata metni döndürür.
    Kullanıcı satırı kilitlendiği için PostgreSQL'de eşzamanlı istekler sınırı aşamaz.
    """
    db.session.query(User.id).filter_by(id=actor.id).with_for_update().one()
    active = Listing.query.filter_by(matched_donor_id=actor.id, listing_type=listing_type, status='matched')
    if listing_type == 'need':
        limit = current_app.config['MAX_PENDING_OFFERS']
        if active.filter(Listing.match_confirmed_at.is_(None)).count() >= limit:
            return (
                f"Aynı anda en fazla {limit} cevap bekleyen teklifiniz olabilir. "
                "Yeni teklif için birinin cevaplanmasını bekleyin veya birini geri çekin."
            )
        return None
    limit = current_app.config['MAX_ACTIVE_CLAIMS']
    if active.count() >= limit:
        return (
            f"Aynı anda en fazla {limit} bağış talebiniz olabilir. "
            "Teslim aldıklarınızı onaylayın veya bir talebinizi geri çekin."
        )
    return None


def _serialize_listing(listing, current_user):
    is_owner = bool(current_user and current_user.id == listing.created_by)
    is_matched = bool(current_user and current_user.id == listing.matched_donor_id)
    is_admin = bool(current_user and current_user.role == 'admin')
    can_view_health_detail = is_owner or is_admin
    is_party = is_owner or is_matched
    is_recipient = bool(current_user) and current_user.id == listing.recipient_id

    # Herkes kendi telefon ve adresini görür. Bağışçı alıcınınkini ancak alıcı elden teslimi seçtiyse ve eşleşme
    # kesinleştiyse görür; kargoda yalnızca gönderi kodunu alır. Yönetici ayrı ve kayıtlı bir istekle açar.
    shares_contact = is_party and listing.is_match_active and listing.delivery_method == 'hand'
    # Eşyayı alacak kişinin tam adı da adresi gibi korunur
    can_view_recipient_name = is_admin or is_recipient or shares_contact

    ldict = listing.to_dict(
        include_contact=is_owner or shares_contact,
        include_claimer=is_matched or shares_contact,
        include_moderation=can_view_health_detail,
    )
    # Kime sorulduğu söylenmez; sırası gelen kişi için ilan zaten açıktır
    held_for = holding_need(listing)
    ldict["is_held"] = held_for is not None and not (current_user and held_for.created_by == current_user.id)
    if is_owner or is_admin:
        ldict["fulfilled_by_id"] = listing.fulfilled_by_id
    if is_party or is_admin:
        ldict.update({
            "delivery_method": listing.delivery_method,
            "needs_cargo_code": listing.needs_cargo_code,
            "cargo_company": listing.cargo_company,
            "cargo_code": listing.cargo_code,
        })
    creator_is_recipient = listing.listing_type == 'need'
    can_view_creator_name = can_view_recipient_name if creator_is_recipient else (is_admin or is_party)
    can_view_partner_name = (is_admin or is_party) if creator_is_recipient else can_view_recipient_name
    raw_creator_name = listing.creator.name if listing.creator else "Bilinmeyen Kullanıcı"
    ldict['creator_name'] = raw_creator_name if can_view_creator_name else mask_name(raw_creator_name)
    ldict['creator_is_verified'] = listing.creator.has_current_verification if listing.creator else False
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
        if is_owner and listing.awaits_owner_approval:
            # Karar verirken yardımcı olması için: bağışçının daha önce tamamladığı teslimat sayısı
            ldict['matched_donor_completed'] = Listing.query.filter(
                Listing.status == 'closed',
                db.or_(
                    db.and_(Listing.listing_type == 'need', Listing.matched_donor_id == listing.matched_donor_id),
                    db.and_(Listing.listing_type == 'donation', Listing.created_by == listing.matched_donor_id),
                ),
            ).count()
        ldict['matched_donor_name'] = (
            listing.matched_donor.name
            if can_view_partner_name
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
        # Bağışı bulunmuş ihtiyaç da onaysız ilan gibi yalnızca ilgililere görünür
        is_waiting_for_donation = listing.fulfilled_by_id is not None and listing.status == 'open'
        if listing.listing_type == 'need' and (listing.approval_status != 'approved' or is_waiting_for_donation):
            is_owner = bool(current_user and current_user.id == listing.created_by)
            is_matched = bool(current_user and current_user.id == listing.matched_donor_id)
            is_admin = bool(current_user and current_user.role == 'admin')
            if not (is_owner or is_matched or is_admin):
                continue
        result.append(_serialize_listing(listing, current_user))
    return jsonify(result), 200


@listings_bp.route('', methods=['POST'])
@login_required
def create_listing():
    """Yeni bir ilan oluşturur. İhtiyaç ilanları rapor doğrulaması tamamlanana kadar beklemeye alınır."""
    if request.is_json:
        data = get_json_dict()
    else:
        data = request.form

    title = clean_text(data.get('title'))[:255]
    description = clean_text(data.get('description'))
    category = clean_text(data.get('category'))[:100]
    listing_type = clean_text(data.get('listing_type')) or 'donation'
    city = clean_text(data.get('city'))[:100] or None
    district = clean_text(data.get('district'))[:100] or None
    contact_phone = clean_text(data.get('contact_phone')) or None
    contact_address = clean_text(data.get('contact_address')) or None

    raw_max_weight = clean_text(data.get('max_weight_kg'))
    max_weight_kg = None
    if listing_type == 'donation' and raw_max_weight:
        if not re.fullmatch(r"[0-9]{1,3}", raw_max_weight) or int(raw_max_weight) == 0:
            return jsonify({"error": "Taşıma sınırını kilo olarak, yalnızca rakamla yazın (örneğin 120)."}), 400
        max_weight_kg = int(raw_max_weight)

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
            clean_image_bytes, ext, image_error = _read_clean_image(file)
            if image_error:
                return image_error

            unique_filename = random_filename(ext)
            upload_folder = _get_listing_upload_dir()
            os.makedirs(upload_folder, exist_ok=True)

            file_path = os.path.join(upload_folder, unique_filename)
            with open(file_path, 'wb') as img_handle:
                img_handle.write(clean_image_bytes)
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
            max_weight_kg=max_weight_kg,
        )
        db.session.add(new_listing)
        db.session.commit()

        # Bağışçıya kimlerin ihtiyacı olduğu değil, yalnızca kaç ihtiyaca uyduğu söylenir
        matching_needs = (
            sum(1 for need in open_needs() if check_suitability(need, new_listing))
            if listing_type == 'donation'
            else 0
        )
        if matching_needs:
            refresh_offers()
            db.session.commit()
        return (
            jsonify(
                {
                    "matching_need_count": matching_needs,
                    "message": (
                        (
                            f"İlanınız yayında. {matching_needs} kişinin ihtiyacına uyuyor, en uzun süredir bekleyenden başlayarak soracağız."
                            if matching_needs
                            else "İlan başarıyla oluşturuldu."
                        )
                        if initial_approval_status == 'approved'
                        else "İhtiyaç ilanınız oluşturuldu. Raporunuz onaylanınca yayınlanacak."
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


@listings_bp.route('/photo-draft', methods=['POST'])
@login_required
@rate_limit(
    bucket="photo_draft",
    limit_config_key="PHOTO_DRAFT_RATE_LIMIT",
    window_config_key="PHOTO_DRAFT_RATE_WINDOW_SECONDS",
    default_limit=15,
    default_window=3600,
)
def draft_listing_from_photo():
    """Bağışçının seçtiği fotoğraftan ilan taslağı hazırlar. Fotoğraf ve taslak kaydedilmez."""
    if g.current_user.role != 'donor':
        return jsonify({"error": "Fotoğraftan ilan hazırlama yalnızca bağışçılar içindir."}), 403
    api_key = (current_app.config.get('EVREN_API_KEY') or '').strip()
    if not api_key:
        return jsonify({"error": "Fotoğraftan doldurma şu an kapalı. Bilgileri kendiniz yazabilirsiniz."}), 503
    file = request.files.get('image')
    if not file or not file.filename:
        return jsonify({"error": "Önce bir fotoğraf seçin."}), 400
    image_bytes, _, image_error = _read_clean_image(file)
    if image_error:
        return image_error

    # Model cevap verene kadar veritabanı bağlantısı boşuna tutulmaz
    db.session.commit()
    try:
        draft = draft_from_photo(
            image_bytes, api_key, current_app.config['EVREN_VISION_MODEL'], current_app.config['EVREN_API_BASE_URL']
        )
    except PhotoServiceError as exc:
        current_app.logger.warning("Fotoğraf taslağı hazırlanamadı: %s", exc)
        return jsonify({"error": "Fotoğraf şu an okunamadı. Bilgileri kendiniz yazabilirsiniz."}), 502
    return jsonify(draft), 200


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
        "closed_listings": sum(1 for l in listings if l.status == 'closed'),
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
    from app.models.document_verification import UploadedDocument, VerificationApplication

    user_reports = HealthReport.query.filter_by(user_id=deleted_user_id).all()
    user_applications = VerificationApplication.query.filter_by(user_id=deleted_user_id).all()
    user_uploaded_docs = UploadedDocument.query.filter_by(user_id=deleted_user_id).all()
    storage_filenames = [r.storage_filename for r in user_reports if r.storage_filename] + [
        d.storage_filename for d in user_uploaded_docs if d.storage_filename
    ]
    report_ids = [r.id for r in user_reports]

    user_listings = Listing.query.filter_by(created_by=deleted_user_id).all()
    listing_ids = [l.id for l in user_listings]
    listing_image_urls = [l.image_url for l in user_listings if l.image_url]

    try:
        if report_ids:
            AuditLog.query.filter(AuditLog.report_id.in_(report_ids)).update(
                {AuditLog.report_id: None}, synchronize_session=False
            )
        detach_listing_references(listing_ids)
        AuditLog.query.filter_by(actor_user_id=deleted_user_id).update(
            {AuditLog.actor_user_id: None}, synchronize_session=False
        )
        ManualVerificationRecord.query.filter_by(admin_user_id=deleted_user_id).update(
            {ManualVerificationRecord.admin_user_id: None}, synchronize_session=False
        )
        VerificationApplication.query.filter_by(verification_reviewer_id=deleted_user_id).update(
            {VerificationApplication.verification_reviewer_id: None}, synchronize_session=False
        )
        User.query.filter_by(verification_reviewer_id=deleted_user_id).update(
            {User.verification_reviewer_id: None}, synchronize_session=False
        )

        # Kullanıcının üstlendiği/talep ettiği ilanlarda kişisel veri bırakma; yarım kalan eşleşmeyi yeniden aç
        for matched_listing in Listing.query.filter_by(matched_donor_id=deleted_user_id).all():
            final_status = 'open' if matched_listing.status == 'matched' else matched_listing.status
            matched_listing.clear_match()
            matched_listing.status = final_status

        # ON DELETE RESTRICT (consent_record_id) nedeniyle önce başvurular ve raporlar silinir
        for application in user_applications:
            db.session.delete(application)
        for report in user_reports:
            db.session.delete(report)
        db.session.flush()

        for consent in ConsentRecord.query.filter_by(user_id=deleted_user_id).all():
            db.session.delete(consent)
        db.session.flush()

        UserSession.query.filter_by(user_id=deleted_user_id).delete(synchronize_session=False)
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
    if not verified_record and not has_verified_application_for_user(user.id):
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

    if user.report_expiry_date and user.report_expiry_date < date.today():
        return jsonify({"error": "Raporun süresi dolmuş. Kullanıcının yeni rapor bilgisiyle başvurması gerekiyor."}), 400

    try:
        user.is_verified = True
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action='user_verified',
            report_id=verified_record.report_id if verified_record else None,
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

    if listing.status != 'matched':
        return jsonify({"error": "Bozulabilecek aktif bir eşleşme bulunmuyor."}), 400

    try:
        listing.clear_match()
        db.session.commit()
        return jsonify({"message": "Eşleşme başarıyla bozuldu ve ilan tekrar açıldı."}), 200
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Eşleşme sıfırlanırken hata oluştu."}), 500


def _get_cargo_listing(listing_id):
    """Kargo işlemi yapılabilecek ilanı veya hata yanıtını döndürür."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return None, (jsonify({"error": "İlan bulunamadı."}), 404)
    if not listing.is_match_active or listing.delivery_method != 'cargo':
        return None, (jsonify({"error": "Bu ilan için bekleyen bir kargo gönderisi yok."}), 409)
    return listing, None


@listings_bp.route('/admin/listings/<int:listing_id>/recipient', methods=['POST'])
@login_required
@admin_required
def admin_view_recipient(listing_id):
    """Kargo gönderisi oluşturmak için alıcının bilgilerini gösterir; her görüntüleme kayda geçer."""
    listing, error = _get_cargo_listing(listing_id)
    if error:
        return error
    record_audit_log(
        actor_user_id=g.current_user.id,
        actor_role=g.current_user.role,
        action='recipient_address_viewed',
        listing_id=listing.id,
        details="Kargo için alıcı bilgileri görüntülendi.",
    )
    db.session.commit()
    response = jsonify(listing.recipient_contact())
    response.headers["Cache-Control"] = "no-store"
    return response, 200


@listings_bp.route('/admin/listings/<int:listing_id>/cargo', methods=['POST'])
@login_required
@admin_required
def admin_set_cargo_code(listing_id):
    """Kargo firmasının verdiği gönderi kodunu kaydeder; bağışçı yalnızca bu kodu görür."""
    listing, error = _get_cargo_listing(listing_id)
    if error:
        return error

    data = get_json_dict()
    company = clean_text(data.get('company'))[:60]
    code = re.sub(r"\s+", "", clean_text(data.get('code')))
    if not company:
        return jsonify({"error": "Kargo firmasını yazın."}), 400
    if not CARGO_CODE_PATTERN.match(code):
        return jsonify({"error": "Kargo kodunu firmanın verdiği gibi yazın (harf, rakam ve tire)."}), 400
    duplicate = Listing.query.filter(
        Listing.id != listing.id, Listing.cargo_code == code, Listing.cargo_company == company
    ).first()
    if duplicate:
        return jsonify({"error": f"Bu kod {duplicate.id} numaralı ilanda kullanılmış. Kodu kontrol edin."}), 409

    try:
        listing.cargo_company = company
        listing.cargo_code = code
        listing.cargo_code_at = utc_now()
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action='cargo_code_saved',
            listing_id=listing.id,
            details=f"Kargo kodu girildi ({company}).",
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Kargo kodu kaydedilirken bir sunucu hatası oluştu."}), 500
    return jsonify({
        "message": "Kargo kodu kaydedildi. Bağışçı artık kodu görüyor.",
        "listing": _serialize_listing(listing, g.current_user),
    }), 200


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
        detach_listing_references([listing.id])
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
    data = get_json_dict()
    claimer_name = clean_text(data.get('claimer_name'))
    claimer_phone = clean_text(data.get('claimer_phone'))
    claimer_address = clean_text(data.get('claimer_address'))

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
        if not actor.has_current_verification:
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
        held_for = holding_need(listing)
        if held_for is not None and held_for.created_by != actor.id:
            return jsonify({"error": HELD_MESSAGE}), 409
        delivery_method = _parse_delivery_method(data)
        if delivery_method is None:
            return jsonify({"error": "Geçersiz teslim şekli."}), 400
        claimer_name = claimer_name[:150]
        claimer_phone = claimer_phone[:20]
    elif listing.listing_type == 'need':
        if actor.role != 'donor':
            return jsonify({"error": "Bu ihtiyaç ilanını sadece bağışçılar (donörler) üstlenebilir."}), 403
        if listing.approval_status != 'approved':
            return jsonify({"error": "Onaylanmamış ihtiyaç ilanları üstlenilemez."}), 400
        if listing.fulfilled_by_id is not None:
            return jsonify({"error": "Bu ihtiyaç için bir bağış bulundu."}), 400
        if listing.has_declined(actor.id):
            return jsonify({"error": "İhtiyaç sahibi bu ilan için teklifinizi daha önce kabul etmedi."}), 403

    try:
        limit_error = _match_limit_error(actor, listing.listing_type)
        if limit_error:
            db.session.rollback()
            return jsonify({"error": limit_error}), 409

        update_values = {
            'matched_donor_id': actor.id,
            'status': 'matched',
            'match_confirmed_at': None,
            'match_requested_at': utc_now(),
        }
        if listing.listing_type == 'donation':
            update_values.update(
                {
                    'claimer_name': claimer_name,
                    'claimer_phone': claimer_phone,
                    'claimer_address': claimer_address,
                    'delivery_method': delivery_method,
                }
            )

        # Bu sırada başka birine ayrıldıysa offered_at değişmiştir ve talep geçmez
        update_query = Listing.query.filter_by(id=listing_id, status='open', offered_at=listing.offered_at)
        if listing.listing_type == 'need':
            update_query = update_query.filter_by(approval_status='approved', fulfilled_by_id=None)

        updated_rows = update_query.update(update_values, synchronize_session=False)
        if updated_rows == 0:
            db.session.rollback()
            return jsonify({"error": "Bu ilan zaten üstlenilmiş veya kapatılmış."}), 400

        if listing.listing_type == 'donation':
            # Kişi bağışı kendi arayıp bulduysa aynı ihtiyacı için ikinci bir ürün önerilmez
            own_need = next((n for n in open_needs(actor.id) if check_suitability(n, listing)), None)
            if own_need:
                _reserve_need(own_need.id, listing.id)

        db.session.commit()
        db.session.refresh(listing)

        msg = (
            (
                "Talebiniz alındı. Kargo kodu hazırlanınca bağışçı paketi gönderecek."
                if delivery_method == 'cargo'
                else "Talebiniz alındı. Bağışçı teslimat için sizi arayacak."
            )
            if listing.listing_type == 'donation'
            else "Teklifiniz iletildi. İhtiyaç sahibi kabul edince teslimat bilgisi burada görünecek."
        )
        return (
            jsonify(
                {
                    "message": msg,
                    "listing": _serialize_listing(listing, actor),
                }
            ),
            200,
        )
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Eşleşme sırasında bir sunucu hatası oluştu."}), 500


HELD_MESSAGE = "Bu bağış önce daha uzun süredir bekleyen birine soruldu. Cevap gelmezse sıra ilerler."


def _reserve_need(need_id, donation_id):
    """İhtiyacı bağışla ilişkilendirip beklemeye alır; ilan bu sırada değiştiyse 0 döner."""
    return Listing.query.filter_by(id=need_id, status='open', fulfilled_by_id=None).update(
        {'fulfilled_by_id': donation_id}, synchronize_session=False
    )


@listings_bp.route('/suggestions', methods=['GET'])
@login_required
def get_suggestions():
    """Onaylı ihtiyaç sahibinin açık ilanlarına uyan bağışları gerekçesiyle döndürür."""
    user = g.current_user
    needs = open_needs(user.id) if user.role == 'disabled' else []
    if not needs:
        return jsonify([]), 200
    if refresh_offers():
        db.session.commit()
    held_until = {}
    available = []
    for donation in open_donations():
        held_for = holding_need(donation)
        if held_for is None:
            available.append(donation)
        elif held_for.created_by == user.id:
            available.append(donation)
            held_until[donation.id] = hold_ends_at(donation).isoformat() + "Z"
    return jsonify([
        {
            "need_id": need.id,
            "need_title": need.title,
            "device": result.device.label,
            "reasons": result.reasons,
            "warnings": result.warnings,
            "donation": _serialize_listing(donation, user),
            "delivery_address": need.contact_address or user.address,
            "held_until": held_until.get(donation.id),
        }
        for need, donation, result in find_suggestions(needs, available)
    ]), 200


@listings_bp.route('/<int:need_id>/suggestion', methods=['POST'])
@login_required
def answer_suggestion(need_id):
    """
    Önerilen bağışa verilen Evet/Hayır cevabını uygular. "Evet" bağışı kişinin ilandaki adresine kargoyla talep eder;
    form doldurulmaz ve adres bağışçıya gösterilmez.
    """
    data = get_json_dict()
    accept = data.get('accept')
    donation_id = data.get('donation_id')
    if not isinstance(accept, bool) or not isinstance(donation_id, int) or isinstance(donation_id, bool):
        return jsonify({"error": "Cevap anlaşılamadı. Sayfayı yenileyip tekrar deneyin."}), 400

    user = g.current_user
    need = db.session.get(Listing, need_id)
    if not need or need.listing_type != 'need' or need.created_by != user.id:
        return jsonify({"error": "İhtiyaç ilanı bulunamadı."}), 404
    donation = db.session.get(Listing, donation_id)
    if not donation or donation.listing_type != 'donation' or not check_suitability(need, donation):
        return jsonify({"error": "Bu bağış artık yayında değil."}), 409

    try:
        if not accept:
            need.dismiss_donation(donation_id)
            if need_id in donation.offer_history:
                # "Hayır" bekleme hakkından düşmez; sıra hemen sonraki kişiye geçer
                remaining = [item for item in donation.offer_history if item != need_id]
                donation.offered_need_ids = ','.join(map(str, remaining)) or None
                donation.offered_at = None
            db.session.flush()
            refresh_offers()
            db.session.commit()
            return jsonify({"message": "Tamam, bunu bir daha sormayacağız. İlanınız yayında kalıyor."}), 200

        if not user.has_current_verification or need.approval_status != 'approved':
            return jsonify({"error": "Bağış alabilmek için raporunuzun onaylı olması gerekiyor."}), 403
        phone = need.contact_phone or user.phone
        address = need.contact_address or user.address
        if not phone or not address:
            return jsonify({"error": "Teslimat için telefon ve adresiniz eksik. Bağışı ilanlardan talep edin."}), 400
        held_for = holding_need(donation)
        if held_for is not None and held_for.created_by != user.id:
            return jsonify({"error": HELD_MESSAGE}), 409
        limit_error = _match_limit_error(user, 'donation')
        if limit_error:
            db.session.rollback()
            return jsonify({"error": limit_error}), 409

        # İki ilan birlikte değişir; biri bu sırada başkasıyla eşleştiyse hiçbiri değişmez
        claimed = Listing.query.filter_by(id=donation_id, status='open', offered_at=donation.offered_at).update(
            {
                'matched_donor_id': user.id,
                'status': 'matched',
                'match_confirmed_at': None,
                'match_requested_at': utc_now(),
                'claimer_name': user.name[:150],
                'claimer_phone': phone[:20],
                'claimer_address': address,
                'delivery_method': 'cargo',
            },
            synchronize_session=False,
        )
        if not claimed or not _reserve_need(need_id, donation_id):
            db.session.rollback()
            return jsonify({"error": "Bu bağış az önce başkasına ayrıldı. Yenisi çıkınca size soracağız."}), 409
        record_audit_log(
            actor_user_id=user.id,
            actor_role=user.role,
            action='suggestion_accepted',
            listing_id=donation_id,
            details=f"İhtiyaç #{need_id} için önerilen bağış kabul edildi.",
        )
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Cevabınız kaydedilirken bir sunucu hatası oluştu."}), 500
    return jsonify({
        "message": "Harika, bağış sizin için ayrıldı. Kargo kodu hazırlanınca bağışçı paketi gönderecek."
    }), 200


CARGO_CODE_PATTERN = re.compile(r"^[A-Za-z0-9-]{4,64}$")


def _parse_delivery_method(data):
    """Teslim şeklini döndürür; belirtilmemişse adresi gizli tutan kargo, geçersizse None."""
    method = clean_text(data.get('delivery_method')) or 'cargo'
    return method if method in ('cargo', 'hand') else None


def _decide_match(listing_id, accept):
    """İhtiyaç sahibinin, ilanını üstlenmek isteyen bağışçı hakkındaki kararını atomik olarak uygular."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404
    if listing.created_by != g.current_user.id:
        return jsonify({"error": "Bu kararı yalnızca ilanın sahibi verebilir."}), 403
    if not listing.awaits_owner_approval:
        return jsonify({"error": "Karar bekleyen bir teklif yok."}), 400

    # Ekranda görülen bağışçı ile karar verilen bağışçının aynı olduğundan emin ol
    donor_id = listing.matched_donor_id
    if clean_text(get_json_dict().get('donor_id')) != str(donor_id):
        return jsonify({"error": "Teklif değişmiş. Sayfayı yenileyip tekrar bakın."}), 409

    data = get_json_dict()
    delivery_method = _parse_delivery_method(data)
    # Alıcı, kabul ederken teslimat bilgilerini düzeltebilir
    contact_phone = clean_text(data.get('contact_phone'))[:20] or listing.contact_phone
    contact_address = clean_text(data.get('contact_address')) or listing.contact_address
    if accept:
        if delivery_method is None:
            return jsonify({"error": "Geçersiz teslim şekli."}), 400
        if not contact_phone or not contact_address:
            return jsonify({"error": "Teslimat için telefon ve adres gerekiyor."}), 400

    pending = Listing.query.filter_by(
        id=listing_id, status='matched', matched_donor_id=donor_id, match_confirmed_at=None
    )
    try:
        if accept:
            updated = pending.update(
                {
                    'match_confirmed_at': utc_now(),
                    'delivery_method': delivery_method,
                    'contact_phone': contact_phone,
                    'contact_address': contact_address,
                },
                synchronize_session=False,
            )
        else:
            declined = ','.join(filter(None, [listing.declined_donor_ids, str(donor_id)]))
            updated = pending.update(
                {
                    'status': 'open',
                    'matched_donor_id': None,
                    'match_requested_at': None,
                    'declined_donor_ids': declined,
                },
                synchronize_session=False,
            )
        if not updated:
            db.session.rollback()
            return jsonify({"error": "Teklif değişmiş. Sayfayı yenileyip tekrar bakın."}), 409
        record_audit_log(
            actor_user_id=g.current_user.id,
            actor_role=g.current_user.role,
            action='match_accepted' if accept else 'match_declined',
            listing_id=listing_id,
            details=f"Bağışçı #{donor_id} için karar verildi.",
        )
        db.session.commit()
        db.session.refresh(listing)
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Karar kaydedilirken bir sunucu hatası oluştu."}), 500

    if not accept:
        message = "Teklifi kabul etmediniz. İlanınız yeniden yayında."
    elif delivery_method == 'hand':
        message = "Bağışçıyı kabul ettiniz. Telefon ve adresiniz artık ona görünüyor."
    else:
        message = "Bağışçıyı kabul ettiniz. Kargo kodu hazırlanıyor, adresiniz bağışçıya gösterilmiyor."
    return jsonify({
        "message": message,
        "listing": _serialize_listing(listing, g.current_user),
    }), 200


@listings_bp.route('/<int:listing_id>/accept-match', methods=['POST'])
@login_required
def accept_match(listing_id):
    """İhtiyaç sahibi bağışçıyı kabul eder; iletişim bilgileri bu andan sonra açılır."""
    return _decide_match(listing_id, accept=True)


@listings_bp.route('/<int:listing_id>/decline-match', methods=['POST'])
@login_required
def decline_match(listing_id):
    """İhtiyaç sahibi bağışçıyı kabul etmez; ilan yeniden açılır."""
    return _decide_match(listing_id, accept=False)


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
        # Vazgeçtiği bağış aynı kişiye yeniden sorulmaz, sıradakine geçer
        for need in listing.linked_needs():
            need.dismiss_donation(listing.id)
        listing.clear_match()
        db.session.flush()
        refresh_offers()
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
    if listing.awaits_owner_approval:
        return jsonify({"error": "Bağışçı henüz kabul edilmediği için teslimat tamamlanamaz."}), 400
    # Kapanınca adres silinir; kargodaki paketin teslim alındığını yalnızca alıcı bilebilir
    if listing.delivery_method == 'cargo' and actor.role != 'admin' and actor.id != listing.recipient_id:
        return jsonify({"error": "Kargoyla gönderilen eşyanın teslimini yalnızca alıcı onaylayabilir."}), 403

    try:
        listing.status = 'closed'
        listing.erase_contact()
        for need in listing.linked_needs():
            need.status = 'closed'
            need.erase_contact()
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
        detach_listing_references([listing.id])
        db.session.delete(listing)
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({"error": "İlan silinirken hata oluştu."}), 500

    _delete_uploaded_listing_image(image_url)
    return jsonify({"message": "İlan başarıyla kaldırıldı."}), 200
