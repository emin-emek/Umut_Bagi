from flask import Blueprint, current_app, g, jsonify, request
from app import db
from app.models.user import User
from app.security import get_csrf_token, login_required, login_user_session, logout_user_session

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')

# --- API (JSON) UÇ NOKTALARI ---


@auth_bp.route('/csrf-token', methods=['GET'])
def csrf_token():
    """İstemcinin yazma isteklerinde kullanacağı CSRF belirtecini döndürür."""
    return jsonify({"csrf_token": get_csrf_token()}), 200


@auth_bp.route('/me', methods=['GET'])
@login_required
def get_me():
    """Oturum açmış aktif kullanıcının bilgilerini döndürür."""
    return jsonify({"user": g.current_user.to_dict(include_private=True)}), 200


@auth_bp.route('/profile', methods=['PUT'])
@login_required
def update_profile():
    """Oturum açmış kullanıcının telefon ve teslimat adresi bilgilerini günceller."""
    data = request.get_json(silent=True) or {}
    user = g.current_user

    phone = (data.get('phone') or '').strip() or None
    address = (data.get('address') or '').strip() or None

    if phone is not None:
        user.phone = phone[:20]
    if address is not None:
        user.address = address

    try:
        db.session.commit()
        return jsonify({
            "message": "İletişim bilgileriniz güncellendi.",
            "user": user.to_dict(include_private=True),
        }), 200
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Profil güncellenirken bir sunucu hatası oluştu."}), 500


@auth_bp.route('/register', methods=['POST'])
def register():
    """Kullanıcı kayıt API uç noktası (admin rolüne açık kayıt kapalıdır)."""
    data = request.get_json(silent=True) or {}

    name = (data.get('name') or '').strip()
    email = (data.get('email') or '').strip().lower()
    role = (data.get('role') or '').strip()
    disability_summary = data.get('disability_summary')
    phone = (data.get('phone') or '').strip()[:20] or None
    address = (data.get('address') or '').strip() or None
    auto_login = bool(data.get('auto_login', False))

    if not name or not email or not role:
        return jsonify({"error": "Eksik parametre. 'name', 'email' ve 'role' zorunludur."}), 400

    if role == 'admin':
        return jsonify({"error": "Yönetici hesabı herkese açık kayıt üzerinden oluşturulamaz."}), 403

    if role not in ['disabled', 'donor']:
        return jsonify({"error": "Geçersiz rol. Rol 'disabled' veya 'donor' olmalıdır."}), 400

    if User.query.filter_by(email=email).first():
        return jsonify({"error": "Bu e-posta adresi zaten kullanımda."}), 400

    try:
        new_user = User(
            name=name,
            email=email,
            role=role,
            disability_summary=disability_summary if role == 'disabled' else None,
            phone=phone,
            address=address,
            is_verified=False,
        )
        db.session.add(new_user)
        db.session.commit()

        payload = {
            "message": "Kullanıcı başarıyla kaydedildi.",
            "user": new_user.to_dict(include_private=True),
        }
        if auto_login:
            login_user_session(new_user)
            payload["csrf_token"] = get_csrf_token()

        return jsonify(payload), 201
    except Exception:
        db.session.rollback()
        return jsonify({"error": "Kayıt işlemi sırasında bir sunucu hatası oluştu."}), 500


@auth_bp.route('/login', methods=['POST'])
def login():
    """Kullanıcı giriş API uç noktası (sunucu taraflı oturum başlatır)."""
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()

    if not email:
        return jsonify({"error": "E-posta adresi zorunludur."}), 400

    user = User.query.filter_by(email=email).first()
    if not user:
        return jsonify({"error": "Kullanıcı bulunamadı."}), 404

    login_user_session(user)

    return (
        jsonify(
            {
                "message": "Giriş başarılı.",
                "user": user.to_dict(include_private=True),
                "csrf_token": get_csrf_token(),
            }
        ),
        200,
    )


@auth_bp.route('/logout', methods=['POST'])
def logout():
    """Aktif kullanıcı oturumunu sunucu tarafında sonlandırır."""
    logout_user_session()
    return (
        jsonify(
            {
                "message": "Çıkış başarılı.",
                "csrf_token": get_csrf_token(),
            }
        ),
        200,
    )


@auth_bp.route('/demo', methods=['POST'])
def demo_login():
    """Yalnızca ENABLE_DEMO_LOGIN=true iken tek tıkla demo girişi sağlar."""
    if not current_app.config.get("ENABLE_DEMO_LOGIN", False):
        return jsonify({"error": "Demo girişi bu ortamda devre dışıdır."}), 403

    data = request.get_json(silent=True) or {}
    role = data.get('role')

    if role not in ['admin', 'donor', 'disabled']:
        return jsonify({"error": "Geçersiz rol."}), 400

    email = f"demo_{role}@umutbagi.local"
    user = User.query.filter_by(email=email).first()

    if not user:
        name_map = {
            'admin': 'Vakıf Yöneticisi',
            'donor': 'Örnek Bağışçı',
            'disabled': 'Örnek İhtiyaç Sahibi',
        }
        user = User(
            name=name_map[role],
            email=email,
            role=role,
            is_verified=(role == 'admin'),
            disability_summary="İhtiyaç sahibi demo hesabı" if role == 'disabled' else None,
            phone="0555 123 45 67" if role == 'disabled' else None,
            address="Dayanışma Mah. Umut Sok. No:1, Muratpaşa / Antalya" if role == 'disabled' else None,
        )
        db.session.add(user)
        db.session.commit()
    elif role == 'disabled' and (not user.phone or not user.address):
        user.phone = user.phone or "0555 123 45 67"
        user.address = user.address or "Dayanışma Mah. Umut Sok. No:1, Muratpaşa / Antalya"
        db.session.commit()

    login_user_session(user)

    return (
        jsonify(
            {
                "message": "Demo girişi başarılı.",
                "user": user.to_dict(include_private=True),
                "csrf_token": get_csrf_token(),
            }
        ),
        200,
    )
