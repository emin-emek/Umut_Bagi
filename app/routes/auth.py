import re
import secrets

from flask import Blueprint, current_app, g, jsonify, request
from app import db
from app.models.user import User
from app.security import get_csrf_token, login_required, login_user_session, logout_user_session

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')

_EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


def _is_valid_email(email: str) -> bool:
    if not email or ".." in email:
        return False
    return bool(_EMAIL_PATTERN.match(email))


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

    if 'phone' in data:
        raw_phone = data.get('phone')
        cleaned_phone = raw_phone.strip() if isinstance(raw_phone, str) else ''
        user.phone = cleaned_phone[:20] if cleaned_phone else None

    if 'address' in data:
        raw_address = data.get('address')
        cleaned_address = raw_address.strip() if isinstance(raw_address, str) else ''
        user.address = cleaned_address if cleaned_address else None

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
    password = data.get('password')
    disability_summary = data.get('disability_summary')
    phone = (data.get('phone') or '').strip()[:20] or None
    address = (data.get('address') or '').strip() or None
    auto_login = bool(data.get('auto_login', False))

    if role == 'admin':
        return jsonify({"error": "Yönetici hesabı herkese açık kayıt üzerinden oluşturulamaz."}), 403

    if not name or not email or not role or not isinstance(password, str) or not password:
        return jsonify({"error": "Eksik parametre. 'name', 'email', 'role' ve 'password' zorunludur."}), 400

    if not _is_valid_email(email):
        return jsonify({"error": "Geçerli bir e-posta adresi giriniz."}), 400

    if len(password) < 8 or not password.strip():
        return jsonify({"error": "Parola en az 8 karakter olmalıdır."}), 400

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
        new_user.set_password(password)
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
    """Kullanıcı giriş API uç noktası (parola doğrulamalı sunucu taraflı oturum başlatır)."""
    data = request.get_json(silent=True) or {}
    email = (data.get('email') or '').strip().lower()
    password = data.get('password')

    if not email or not isinstance(password, str) or not password:
        return jsonify({"error": "E-posta ve parola zorunludur."}), 400

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "E-posta veya parola hatalı."}), 401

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
        user.set_password(secrets.token_urlsafe(24))
        db.session.add(user)
        db.session.commit()
    else:
        changed = False
        if not user.password_hash:
            user.set_password(secrets.token_urlsafe(24))
            changed = True
        if role == 'disabled' and (not user.phone or not user.address):
            user.phone = user.phone or "0555 123 45 67"
            user.address = user.address or "Dayanışma Mah. Umut Sok. No:1, Muratpaşa / Antalya"
            changed = True
        if changed:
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
