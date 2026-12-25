"""Kargo firmasının paket durumunu bildirdiği uç nokta. Kullanım: docs/kargo-baglantisi.md"""
import hashlib
import hmac
import time

from flask import Blueprint, current_app, jsonify, request

from app import db
from app.security import clean_text, get_json_dict
from app.services.shipping import CARRIER_EVENTS, apply_carrier_event

carrier_bp = Blueprint('carrier', __name__, url_prefix='/kargo')

_MAX_BODY_BYTES = 4096
# Ele geçirilmiş eski bir bildirim bu süreden sonra yeniden gönderilemez
_MAX_AGE_SECONDS = 300


def sign_carrier_event(secret, timestamp, body):
    """Bildirimin imzası: HMAC-SHA256(anahtar, zaman + "." + gövde), onaltılık."""
    return hmac.new(secret.encode(), f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


def _is_authentic(secret, body):
    timestamp = request.headers.get('X-Kargo-Zaman', '')
    signature = request.headers.get('X-Kargo-Imza', '')
    if not (timestamp.isascii() and timestamp.isdigit() and len(timestamp) <= 12 and signature.isascii()):
        return False
    if abs(time.time() - int(timestamp)) > _MAX_AGE_SECONDS:
        return False
    return hmac.compare_digest(sign_carrier_event(secret, timestamp, body), signature.lower())


@carrier_bp.route('/olay', methods=['POST'])
def carrier_event():
    """İmzalı {"code": "UB-...", "event": "picked_up" | "delivered"} bildirimini pakete işler."""
    secret = current_app.config.get('CARGO_WEBHOOK_SECRET')
    if not secret:
        return jsonify({"error": "Bağlı bir kargo firması yok."}), 404
    if (request.content_length or 0) > _MAX_BODY_BYTES:
        return jsonify({"error": "Bildirim çok büyük."}), 413
    if not _is_authentic(secret, request.get_data()):
        return jsonify({"error": "İmza veya zaman geçersiz."}), 401

    data = get_json_dict()
    event = clean_text(data.get('event'))
    if event not in CARRIER_EVENTS:
        return jsonify({"error": "Geçersiz olay. 'picked_up' veya 'delivered' gönderin."}), 400
    try:
        result = apply_carrier_event(clean_text(data.get('code')), event, 'kargo firması')
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Kargo bildirimi işlenemedi")
        return jsonify({"error": "Bildirim işlenemedi, yeniden gönderin."}), 500
    if result == 'unknown':
        return jsonify({"error": "Bu kodla bir paket yok."}), 404
    if result == 'rejected':
        return jsonify({"error": "Paket bu bildirime uygun durumda değil."}), 409
    return jsonify({"result": result}), 200
