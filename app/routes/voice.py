from flask import Blueprint, current_app, g, jsonify, request

from app.security import login_required
from app.services.voice_assistant import analyze_voice_transcript

voice_bp = Blueprint("voice", __name__, url_prefix="/voice")


@voice_bp.route("/parse", methods=["POST"])
@login_required
def parse_voice_command():
    """Sesli komut metnini yapılandırılmış ilan/talep taslağına dönüştürür."""
    data = request.get_json(silent=True) or {}
    transcript = (data.get("transcript") or "").strip()

    if not transcript:
        return jsonify({"error": "Konuşma metni boş olamaz."}), 400

    if len(transcript) > 2000:
        return jsonify({"error": "Konuşma metni en fazla 2000 karakter olabilir."}), 400

    user = g.current_user
    if user.role not in ("disabled", "donor"):
        return jsonify({"error": "Sesli ilan asistanı yalnızca ihtiyaç sahibi veya bağışçı hesapları içindir."}), 403

    default_type = "need" if user.role == "disabled" else "donation"
    listing_type = (data.get("listing_type") or default_type).strip()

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
        api_key=current_app.config.get("GEMINI_API_KEY"),
        model=current_app.config.get("GEMINI_MODEL", "gemini-2.5-flash"),
    )
    return jsonify(result), 200
