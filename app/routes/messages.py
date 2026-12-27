"""Eşleşen iki kişinin mesajlaşması ve yöneticinin şikâyet edilen konuşmaları incelemesi."""
from flask import Blueprint, g, jsonify, request

from app import db
from app.models.listing import Listing
from app.models.message import Conversation, Message
from app.privacy import is_accepted
from app.security import admin_required, clean_text, get_json_dict, login_required, rate_limit
from app.services import messages
from app.services.report_service import record_audit_log

messages_bp = Blueprint('messages', __name__, url_prefix='/messages')

NOT_FOUND = "Konuşma bulunamadı."


def _no_store(body, status=200):
    response = jsonify(body)
    response.headers["Cache-Control"] = "no-store"
    return response, status


def _own_listing(listing_id):
    """Kişinin eşleştiği ilan; başkasının ilanı ile olmayan ilan ayırt edilemez."""
    listing = db.session.get(Listing, listing_id)
    return listing if messages.can_read(listing, g.current_user) else None


def _state(listing, conversation):
    return {
        "closed_text": messages.closed_text(listing, conversation, g.current_user),
        "can_reopen": messages.can_reopen(listing, conversation, g.current_user),
        "can_report": messages.can_report(conversation),
    }


@messages_bp.route('/<int:listing_id>', methods=['GET'])
@login_required
def list_messages(listing_id):
    """Konuşmayı döndürür ve gelenleri okundu sayar. `after` verilirse yalnızca daha yeni mesajlar gelir."""
    listing = _own_listing(listing_id)
    if listing is None:
        return jsonify({"error": NOT_FOUND}), 404
    conversation = messages.find_conversation(listing)
    rows = []
    if conversation is not None:
        rows = (
            Message.query.filter(
                Message.conversation_id == conversation.id,
                Message.id > (request.args.get('after', type=int) or 0),
            ).order_by(Message.id).all()
        )
        rows = [messages.serialize(row, g.current_user.id) for row in rows]
        if messages.mark_read(conversation, g.current_user):
            db.session.commit()
    return _no_store({
        "messages": rows, "unread": messages.unread_count(g.current_user), **_state(listing, conversation),
    })


@messages_bp.route('/<int:listing_id>', methods=['POST'])
@login_required
@rate_limit("message", "MESSAGE_RATE_LIMIT", "MESSAGE_RATE_WINDOW_SECONDS", 30, 300)
def send_message(listing_id):
    listing = _own_listing(listing_id)
    if listing is None:
        return jsonify({"error": NOT_FOUND}), 404
    body = clean_text(get_json_dict().get('body'))
    if not body:
        return jsonify({"error": "Önce mesajınızı yazın."}), 400
    if len(body) > messages.MAX_LENGTH:
        return jsonify({"error": f"Mesaj en fazla {messages.MAX_LENGTH} karakter olabilir."}), 400
    # Durum kilit altında okunur; tam o anda kapatılan konuşmaya mesaj düşmez
    conversation = messages.lock(messages.get_or_create_conversation(listing))
    closed = messages.closed_text(listing, conversation, g.current_user)
    if closed:
        return jsonify({"error": closed}), 409
    blocked = messages.check_body(listing, g.current_user, body)
    if blocked:
        error = messages.block(listing, g.current_user, body, blocked)
        db.session.commit()
        return _no_store({"error": error}, 400)
    message = messages.send(listing, g.current_user, body)
    db.session.commit()
    return _no_store({"message": messages.serialize(message, g.current_user.id)}, 201)


@messages_bp.route('/<int:listing_id>/state', methods=['POST'])
@login_required
def set_state(listing_id):
    """Kişi konuşmayı istediği an kapatabilir; kapatan kişi yeniden açabilir."""
    listing = _own_listing(listing_id)
    if listing is None or listing.status != 'matched':
        return jsonify({"error": NOT_FOUND}), 404
    conversation = messages.lock(messages.get_or_create_conversation(listing))
    if is_accepted(get_json_dict().get('closed')):
        if conversation.closed_by_id is None:
            conversation.closed_by_id = g.current_user.id
    elif messages.can_reopen(listing, conversation, g.current_user):
        conversation.closed_by_id = None
    else:
        return jsonify({"error": "Bu konuşmayı siz açamazsınız."}), 409
    db.session.commit()
    return _no_store(_state(listing, conversation))


@messages_bp.route('/<int:listing_id>/report', methods=['POST'])
@login_required
@rate_limit("complaint", "COMPLAINT_RATE_LIMIT", "COMPLAINT_RATE_WINDOW_SECONDS", 20, 3600)
def report_conversation(listing_id):
    listing = _own_listing(listing_id)
    conversation = messages.find_conversation(listing) if listing else None
    if conversation is None:
        return jsonify({"error": NOT_FOUND}), 404
    reason = clean_text(get_json_dict().get('reason'))
    if reason not in messages.REASONS:
        return jsonify({"error": "Şikâyetinizin nedenini seçin."}), 400
    messages.lock(conversation)
    if not messages.can_report(conversation):
        return jsonify({"error": "Bu konuşma zaten incelendi veya inceleniyor."}), 409
    messages.report(conversation, g.current_user, reason)
    db.session.commit()
    return _no_store(_state(listing, conversation))


# --- Yönetici: yalnızca şikâyet edilen veya denetimin durdurduğu konuşmalar ---


def _reported(conversation_id):
    return Conversation.query.filter_by(id=conversation_id, report_status='open').first()


@messages_bp.route('/admin/reports', methods=['GET'])
@login_required
@admin_required
def list_reports():
    """İncelenecek konuşmaları içeriği olmadan listeler."""
    rows = Conversation.query.filter_by(report_status='open').order_by(Conversation.id).all()
    reports = []
    for row in rows:
        by_filter = messages.stopped_by_filter(row)
        reported_id = messages.blocked_sender(row) if by_filter else (
            row.partner_id if row.reported_by_id == row.creator_id else row.creator_id
        )
        reported, other = (row.creator, row.partner) if reported_id == row.creator_id else (row.partner, row.creator)
        reports.append({
            "id": row.id,
            "title": row.listing.title,
            "reason": (messages.BLOCK_LABELS if by_filter else messages.REASONS).get(row.report_reason, row.report_reason),
            "reporter": None if by_filter else other.name,
            "reported": reported.name,
        })
    return _no_store({"reports": reports})


@messages_bp.route('/admin/reports/<int:conversation_id>', methods=['GET'])
@login_required
@admin_required
def view_report(conversation_id):
    """Şikâyet edilen konuşmanın mesajlarını açar; her açılış denetim kaydına yazılır."""
    row = _reported(conversation_id)
    if row is None:
        return jsonify({"error": NOT_FOUND}), 404
    record_audit_log(
        actor_user_id=g.current_user.id, actor_role=g.current_user.role, action='messages_viewed',
        listing_id=row.listing_id, details=f"İncelenen konuşma #{row.id} açıldı.",
    )
    db.session.commit()
    return _no_store({"messages": messages.messages_for_review(row)})


@messages_bp.route('/admin/reports/<int:conversation_id>/decide', methods=['POST'])
@login_required
@admin_required
def decide_report(conversation_id):
    row = _reported(conversation_id)
    if row is None or messages.lock(row).report_status != 'open':
        return jsonify({"error": "Bu şikâyet zaten sonuçlanmış."}), 409
    reopen = is_accepted(get_json_dict().get('reopen'))
    if not reopen:
        result = "Konuşma kapalı kalacak."
    elif row.closed_by_id is not None:
        result = "Sorun yok olarak kaydedildi. Taraflardan biri kapattığı için konuşma kapalı kalıyor."
    else:
        result = "Konuşma yeniden açıldı."
    messages.decide_report(row, reopen)
    record_audit_log(
        actor_user_id=g.current_user.id, actor_role=g.current_user.role, action='message_report_decided',
        listing_id=row.listing_id,
        details=f"Konuşma #{row.id} incelendi, {'sorun bulunmadı' if reopen else 'kapalı bırakıldı'}.",
    )
    db.session.commit()
    return jsonify({"message": result}), 200
