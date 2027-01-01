from flask import Blueprint, current_app, g, jsonify, request

from app.security import clean_text, get_json_dict, login_required, rate_limit, session_required
from app.services.voice_assistant import (
    REGISTRATION_ANSWERS,
    analyze_voice_transcript,
    clean_spoken_address,
    normalize_spoken_phone,
    parse_registration_answer,
)
from app.services.voice_listing import parse_listing_answer

voice_bp = Blueprint("voice", __name__, url_prefix="/voice")


@voice_bp.route("/parse", methods=["POST"])
@login_required
@rate_limit("voice_listing", "VOICE_LISTING_RATE_LIMIT", "VOICE_LISTING_RATE_WINDOW_SECONDS", 60, 300)
def parse_voice_command():
    """Sesli komut metnini yapılandırılmış ilan/talep taslağına dönüştürür."""
    data = get_json_dict()
    transcript = clean_text(data.get("transcript"))

    if not transcript:
        return jsonify({"error": "Konuşma metni boş olamaz."}), 400

    if len(transcript) > 2000:
        return jsonify({"error": "Konuşma metni en fazla 2000 karakter olabilir."}), 400

    user = g.current_user
    if user.role not in ("disabled", "donor"):
        return jsonify({"error": "Sesli ilan asistanı yalnızca ihtiyaç sahibi veya bağışçı hesapları içindir."}), 403

    default_type = "need" if user.role == "disabled" else "donation"
    listing_type = clean_text(data.get("listing_type")) or default_type

    if listing_type == "need":
        if user.role != "disabled":
            return jsonify({"error": "Sadece ihtiyaç sahipleri sesli ihtiyaç talebi oluşturabilir."}), 403
    elif listing_type == "donation":
        if user.role != "donor":
            return jsonify({"error": "Sadece bağışçılar sesli bağış ilanı oluşturabilir."}), 403
    else:
        return jsonify({"error": "Geçersiz veya rolünüzle uyumsuz ilan türü."}), 400

    current_draft = data.get("current_draft")
    if current_draft is not None and not isinstance(current_draft, dict):
        return jsonify({"error": "Taslak formatı geçersiz."}), 400

    result = analyze_voice_transcript(
        transcript=transcript,
        listing_type=listing_type,
        current_draft=current_draft,
        api_key=current_app.config.get("EVREN_API_KEY"),
        model=current_app.config.get("EVREN_MODEL", "auto"),
        base_url=current_app.config.get("EVREN_API_BASE_URL", "https://evren-llmapi.ssyz.org.tr/v1"),
    )
    return jsonify(result), 200


def _evren_settings():
    return {
        "api_key": current_app.config.get("EVREN_API_KEY"),
        "model": current_app.config.get("EVREN_MODEL", "auto"),
        "base_url": current_app.config.get("EVREN_API_BASE_URL", "https://evren-llmapi.ssyz.org.tr/v1"),
    }


@voice_bp.route("/listing-answer", methods=["POST"])
@login_required
@rate_limit("voice_listing", "VOICE_LISTING_RATE_LIMIT", "VOICE_LISTING_RATE_WINDOW_SECONDS", 60, 300)
def parse_listing_voice_answer():
    """Sesle ilan açarken sorulan tek sorunun cevabını ayıklar. Cevap kaydedilmez."""
    listing_type = {"disabled": "need", "donor": "donation"}.get(g.current_user.role)
    if listing_type is None:
        return jsonify({"error": "Sesli ilan yalnızca ihtiyaç sahibi veya bağışçı hesapları içindir."}), 403
    data = get_json_dict()
    transcript = clean_text(data.get("transcript"))
    if not transcript:
        return jsonify({"error": "Cevabınız boş olamaz."}), 400
    if len(transcript) > 1000:
        return jsonify({"error": "Cevap en fazla 1000 karakter olabilir."}), 400
    try:
        value, message = parse_listing_answer(
            clean_text(data.get("field")), transcript, listing_type, **_evren_settings()
        )
    except ValueError:
        return jsonify({"error": "Geçersiz soru."}), 400
    return jsonify({"value": value, "message": message}), 200


@voice_bp.route("/register-parse", methods=["POST"])
@session_required
@rate_limit(
    bucket="voice_register",
    limit_config_key="VOICE_REGISTER_RATE_LIMIT",
    window_config_key="VOICE_REGISTER_RATE_WINDOW_SECONDS",
    default_limit=30,
    default_window=60,
)
def parse_voice_registration():
    """Sesli kayıtta sorulan tek alanın cevabını yerel olarak ayıklar. Parola buraya gönderilmez."""
    data = get_json_dict()
    field = clean_text(data.get("field"))
    transcript = clean_text(data.get("transcript"))

    if field not in REGISTRATION_ANSWERS:
        return jsonify({"error": "Geçersiz alan adı."}), 400
    if not transcript:
        return jsonify({"error": "Konuşma metni boş olamaz."}), 400
    if len(transcript) > 500:
        return jsonify({"error": "Cevap en fazla 500 karakter olabilir."}), 400

    value, message = parse_registration_answer(field, transcript)
    return jsonify({"field": field, "value": value, "message": message}), 200


@voice_bp.route("/contact-parse", methods=["POST"])
@login_required
def parse_voice_contact():
    """Sesli söylenen telefon veya adres metnini temizler."""
    data = get_json_dict()
    field = clean_text(data.get("field"))
    transcript = clean_text(data.get("transcript"))

    if not transcript:
        return jsonify({"error": "Konuşma metni boş olamaz."}), 400

    if field == "phone":
        normalized = normalize_spoken_phone(transcript)
        if not normalized:
            return jsonify({"error": "Telefon numarası algılanamadı, lütfen tekrar söyleyin."}), 400
        return jsonify({"field": "phone", "value": normalized}), 200

    if field == "address":
        cleaned = clean_spoken_address(transcript)
        return jsonify({"field": "address", "value": cleaned}), 200

    return jsonify({"error": "Geçersiz alan adı."}), 400
