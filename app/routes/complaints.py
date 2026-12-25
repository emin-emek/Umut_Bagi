"""İlan şikâyeti gönderme ve yöneticinin şikâyetler hakkında karar vermesi."""
from flask import Blueprint, g, jsonify
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.complaint import Complaint
from app.models.listing import Listing
from app.routes.main import is_visible_to
from app.security import admin_required, clean_text, get_json_dict, login_required, rate_limit
from app.services import complaints
from app.services.report_service import record_audit_log

complaints_bp = Blueprint('complaints', __name__, url_prefix='/listings')

ALREADY_ERROR = "Bu ilanı zaten şikâyet ettiniz. Yönetici inceleyince haber veririz."


@complaints_bp.route('/<int:listing_id>/complaint', methods=['POST'])
@login_required
@rate_limit("complaint", "COMPLAINT_RATE_LIMIT", "COMPLAINT_RATE_WINDOW_SECONDS", 20, 3600)
def create_complaint(listing_id):
    """Üyenin ilanı yöneticiye bildirmesini sağlar; ilan kendiliğinden kalkmaz."""
    user = g.current_user
    if user.role == 'admin':
        return jsonify({"error": "Yönetici ilanı doğrudan kaldırabilir."}), 403
    listing = db.session.get(Listing, listing_id)
    if not listing or not is_visible_to(listing, user):
        return jsonify({"error": "İlan bulunamadı."}), 404
    if listing.created_by == user.id:
        return jsonify({"error": "Kendi ilanınızı şikâyet edemezsiniz. İsterseniz kaldırabilirsiniz."}), 400
    data = get_json_dict()
    reason, detail = clean_text(data.get('reason')), clean_text(data.get('detail'))
    if reason not in complaints.REASONS:
        return jsonify({"error": "Şikâyetinizin nedenini seçin."}), 400
    if reason == complaints.OTHER and not detail:
        return jsonify({"error": "Nedeni birkaç kelimeyle yazın."}), 400
    if len(detail) > complaints.MAX_DETAIL:
        return jsonify({"error": f"Açıklama en fazla {complaints.MAX_DETAIL} karakter olabilir."}), 400
    db.session.add(Complaint(listing_id=listing.id, user_id=user.id, reason=reason, detail=detail or None))
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return jsonify({"error": ALREADY_ERROR}), 409
    return jsonify({"message": "Şikâyetiniz yöneticiye iletildi. İlan sahibi kimin şikâyet ettiğini görmez."}), 201


@complaints_bp.route('/admin/complaints', methods=['GET'])
@login_required
@admin_required
def list_complaints():
    """Karar bekleyen şikâyetleri ilana göre toplanmış olarak döndürür."""
    response = jsonify({"listings": complaints.open_complaints_by_listing()})
    response.headers["Cache-Control"] = "no-store"
    return response, 200


@complaints_bp.route('/admin/listings/<int:listing_id>/complaints/dismiss', methods=['POST'])
@login_required
@admin_required
def dismiss_complaints(listing_id):
    """Yöneticinin gördüğü şikâyetleri, ilan yayında kalacak biçimde kapatır."""
    listing = db.session.get(Listing, listing_id)
    if not listing:
        return jsonify({"error": "İlan bulunamadı."}), 404
    ids = get_json_dict().get('complaint_ids')
    if not isinstance(ids, list) or not all(type(item) is int for item in ids):
        return jsonify({"error": "Hangi şikâyetlerin kapatılacağı anlaşılamadı. Sayfayı yenileyin."}), 400
    closed = complaints.dismiss(listing, ids)
    if not closed:
        return jsonify({"error": "Bu şikâyetler zaten kapatılmış."}), 409
    record_audit_log(
        actor_user_id=g.current_user.id, actor_role=g.current_user.role, action='complaints_dismissed',
        listing_id=listing.id, details=f"{closed} şikâyet incelendi, ilan yayında bırakıldı.",
    )
    db.session.commit()
    return jsonify({"message": "Şikâyet kapatıldı, ilan yayında kalıyor."}), 200
