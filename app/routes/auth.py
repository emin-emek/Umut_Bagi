import os
import re
import secrets

from flask import Blueprint, current_app, g, jsonify, request, session
from app import db
from app.models.report import utc_now
from app.models.user import User
from app.services import fast_login
from app.services.phone import normalize_mobile
from app import two_factor
from app.privacy import (
    ACCOUNT_CONSENT_TEXT,
    ACCOUNT_CONSENT_VERSION,
    add_consent_record,
    add_notice_record,
    is_accepted,
)
from app.security import (
    begin_two_factor,
    clean_text,
    get_csrf_token,
    get_json_dict,
    login_required,
    login_user_session,
    logout_user_session,
    pending_two_factor_user,
    release_login_attempt,
    reserve_login_attempt,
    reserve_registration,
    reserve_two_factor_attempt,
    reset_rate_limits_for_two_factor,
)

auth_bp = Blueprint('auth', __name__, url_prefix='/auth')

_EMAIL_PATTERN = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+$")


PHONE_ERROR = "Cep telefonunuzu 05 ile başlayarak 11 hane yazın."
MIN_ADDRESS_LENGTH = 15
# Demo hesaplarının örnek numaraları; giriş numarası değildir
DEMO_PHONES = {"disabled": "0555 123 45 67", "donor": "0555 765 43 21"}


def _is_guessable_number(password, phone):
    """Yalnızca rakamdan oluşan parolalarda (sesli kayıt böyle ister) kolay tahmin edilenleri yakalar."""
    if not password.isdigit():
        return False
    steps = {(int(b) - int(a)) % 10 for a, b in zip(password, password[1:])}
    return len(set(password)) < 3 or steps in ({1}, {9}) or password in re.sub(r'\D', '', phone or '')


def _login_identifier(value):
    """Giriş kutusuna yazılanı e-posta veya standart biçimli telefona çevirir."""
    value = clean_text(value)
    return value.lower() if '@' in value else (normalize_mobile(value) or value.lower())


def _is_valid_email(email: str) -> bool:
    if not email or len(email) > 255 or ".." in email:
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
    data = get_json_dict()
    user = g.current_user

    if 'phone' in data:
        raw_phone = data.get('phone')
        cleaned_phone = raw_phone.strip() if isinstance(raw_phone, str) else ''
        if user.login_phone:
            # Bu numara aynı zamanda giriş bilgisidir; boş, hatalı veya başkasının numarası olamaz
            cleaned_phone = normalize_mobile(cleaned_phone)
            if not cleaned_phone:
                return jsonify({"error": PHONE_ERROR}), 400
            if User.query.filter(User.login_phone == cleaned_phone, User.id != user.id).first():
                return jsonify({"error": "Bu telefon numarası zaten kullanımda."}), 400
            if cleaned_phone != user.login_phone:
                user.phone_verified_at = None
            user.login_phone = cleaned_phone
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
    data = get_json_dict()

    name = clean_text(data.get('name'))[:255]
    email = clean_text(data.get('email')).lower()
    role = clean_text(data.get('role'))
    password = data.get('password')
    # Hızlı Giriş'ten gelen kişinin numarası istekten değil, doğrulandığı oturumdan alınır; parola gerekmez
    via_fast_login = is_accepted(data.get('fast_login'))
    phone = fast_login.remembered_phone() if via_fast_login else normalize_mobile(clean_text(data.get('phone')))
    if via_fast_login and phone is None:
        return jsonify({"error": "Numara doğrulamasının süresi doldu. Hızlı Giriş ile yeniden başlayın."}), 401
    # Bağışçı eşya almaz; adresi sorulmaz ve gönderilse de saklanmaz
    address = (clean_text(data.get('address')) or None) if role == 'disabled' else None
    auto_login = bool(data.get('auto_login', False))

    if role == 'admin':
        return jsonify({"error": "Yönetici hesabı herkese açık kayıt üzerinden oluşturulamaz."}), 403

    if not name or not role or (not via_fast_login and (not isinstance(password, str) or not password)):
        return jsonify({"error": "Ad soyad, telefon, üyelik türü ve parola zorunludur."}), 400

    if not phone:
        return jsonify({"error": PHONE_ERROR}), 400

    if email and not _is_valid_email(email):
        return jsonify({"error": "Geçerli bir e-posta adresi giriniz."}), 400

    if not via_fast_login and (len(password) < 8 or not password.strip()):
        return jsonify({"error": "Parola en az 8 karakter olmalıdır."}), 400

    if not via_fast_login and _is_guessable_number(password, phone):
        return jsonify({"error": "Bu parola kolay tahmin edilir. Ardışık veya aynı rakamları ve telefon numaranızı kullanmayın."}), 400

    if role not in ['disabled', 'donor']:
        return jsonify({"error": "Geçersiz rol. Rol 'disabled' veya 'donor' olmalıdır."}), 400

    if role == 'disabled' and len(address or '') < MIN_ADDRESS_LENGTH:
        return jsonify({"error": "Eşyanın size ulaşabilmesi için açık adresinizi il ve ilçesiyle yazın."}), 400

    if not is_accepted(data.get('notice_read')):
        return jsonify({"error": "Devam etmek için aydınlatma metnini okuduğunuzu belirtin."}), 400

    # Bu rolü seçmek engellilik bilgisini açıklar; özel nitelikli veri için ayrıca açık rıza gerekir (KVKK m. 6)
    if role == 'disabled' and not is_accepted(data.get('health_consent')):
        return jsonify({"error": "İhtiyaç sahibi hesabı açabilmemiz için açık rızanız gerekiyor."}), 400

    limited_response = reserve_registration()
    if limited_response is not None:
        return limited_response

    if User.query.filter_by(login_phone=phone).first():
        return jsonify({"error": "Bu telefon numarası zaten kullanımda. Giriş yapmayı deneyin."}), 400
    if email and User.query.filter_by(email=email).first():
        return jsonify({"error": "Bu e-posta adresi zaten kullanımda."}), 400

    limited_response = reserve_registration(new_account=True)
    if limited_response is not None:
        return limited_response

    try:
        new_user = User(
            name=name,
            email=email or None,
            role=role,
            phone=phone,
            login_phone=phone,
            phone_verified_at=utc_now() if via_fast_login else None,
            address=address,
            is_verified=False,
        )
        if not via_fast_login:
            new_user.set_password(password)
        db.session.add(new_user)
        db.session.flush()
        add_notice_record(new_user.id)
        if role == 'disabled':
            add_consent_record(new_user.id, ACCOUNT_CONSENT_VERSION, ACCOUNT_CONSENT_TEXT)
        db.session.commit()

        payload = {
            "message": "Kullanıcı başarıyla kaydedildi.",
            "user": new_user.to_dict(include_private=True),
        }
        session.pop('fast_login_phone', None)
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
    data = get_json_dict()
    identifier = _login_identifier(data.get('identifier') or data.get('email'))
    password = data.get('password')

    if not identifier or not isinstance(password, str) or not password:
        return jsonify({"error": "Telefon (veya e-posta) ve parola zorunludur."}), 400

    limited_response = reserve_login_attempt(identifier)
    if limited_response is not None:
        return limited_response

    column = User.email if '@' in identifier else User.login_phone
    user = User.query.filter(column == identifier).first()
    if not user or not user.check_password(password):
        return jsonify({"error": "Telefon, e-posta veya parola hatalı."}), 401

    release_login_attempt(identifier)

    if user.role == 'admin' and current_app.config.get("ADMIN_2FA_REQUIRED", True):
        begin_two_factor(user)
        return jsonify({
            "message": "Doğrulama kodu gerekiyor.",
            "two_factor": "verify" if user.totp_confirmed_at else "setup",
            "csrf_token": get_csrf_token(),
        }), 202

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


@auth_bp.route('/2fa/setup', methods=['POST'])
def two_factor_setup():
    """İlk girişinde yöneticiye doğrulama uygulamasına ekleyeceği karekodu ve anahtarı döndürür."""
    user = pending_two_factor_user()
    if user is None:
        return jsonify({"error": "Oturum süresi doldu. Lütfen yeniden giriş yapın."}), 401
    if user.totp_confirmed_at is not None:
        return jsonify({"error": "İki adımlı doğrulama zaten kurulmuş."}), 409
    try:
        response = jsonify(two_factor.enrollment(user))
    except RuntimeError as exc:
        current_app.logger.error("İki adımlı doğrulama kurulamadı: %s", exc)
        return jsonify({"error": "Sunucu şifreleme ayarı eksik (REPORT_ENCRYPTION_KEY)."}), 500
    response.headers["Cache-Control"] = "no-store"
    return response, 200


@auth_bp.route('/2fa/verify', methods=['POST'])
def two_factor_verify():
    """Tek kullanımlık kodu doğrular ve yönetici oturumunu başlatır."""
    user = pending_two_factor_user()
    if user is None:
        return jsonify({"error": "Oturum süresi doldu. Lütfen yeniden giriş yapın."}), 401

    limited_response = reserve_two_factor_attempt(user.id)
    if limited_response is not None:
        return limited_response

    code = clean_text(get_json_dict().get('code')).replace(' ', '')
    if not two_factor.verify_code(user, code):
        return jsonify({"error": "Kod hatalı veya süresi geçmiş. Uygulamadaki yeni kodu girin."}), 401

    reset_rate_limits_for_two_factor(user.id)
    login_user_session(user)
    return jsonify({
        "message": "Giriş başarılı.",
        "user": user.to_dict(include_private=True),
        "csrf_token": get_csrf_token(),
    }), 200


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

    data = get_json_dict()
    role = data.get('role')

    if role not in ['admin', 'donor', 'disabled']:
        return jsonify({"error": "Geçersiz rol."}), 400

    # Demo girişi parolasızdır; üretimde yönetici yetkisi vermesi iki adımlı girişi anlamsız kılar
    if role == 'admin' and os.environ.get("FLASK_ENV", "").strip().lower() == "production":
        return jsonify({"error": "Yönetici demo girişi canlı ortamda kapalıdır."}), 403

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
            phone=DEMO_PHONES.get(role),
            address="Dayanışma Mah. Umut Sok. No:1, Muratpaşa / Antalya" if role == 'disabled' else None,
        )
        user.set_password(secrets.token_urlsafe(24))
        db.session.add(user)
        db.session.commit()
    else:
        # Eski demo hesabı da SMS denemesini gösterebilsin; numaralar örnektir
        changed = False
        if not user.password_hash:
            user.set_password(secrets.token_urlsafe(24))
            changed = True
        if DEMO_PHONES.get(role) and not user.phone:
            user.phone = DEMO_PHONES[role]
            changed = True
        if role == 'disabled' and not user.address:
            user.address = user.address or "Dayanışma Mah. Umut Sok. No:1, Muratpaşa / Antalya"
            changed = True
        if changed:
            db.session.commit()

    if user.phone and user.phone_verified_at is None:
        user.phone_verified_at = utc_now()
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
