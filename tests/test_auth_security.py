import sqlite3

import pytest
from cryptography.fernet import Fernet

from app import create_app, db, ensure_schema_columns
from app.models.user import User


@pytest.fixture
def auth_app_ctx(tmp_path):
    db_file = tmp_path / "test_auth_security.db"
    fernet_key = Fernet.generate_key().decode("utf-8")

    app = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-secret-key-auth-security-12345",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "REPORT_ENCRYPTION_KEY": fernet_key,
            "ENABLE_DEMO_LOGIN": False,
            "CSRF_ENABLED": True,
            "VOICE_REGISTER_RATE_LIMIT": 20,
            "VOICE_REGISTER_RATE_WINDOW_SECONDS": 60,
        }
    )

    with app.app_context():
        db.create_all()
        disabled_user = User(
            name="Ayşe Demir",
            email="ayse.sec@example.com",
            role="disabled",
            is_verified=False,
            phone="0532 111 22 33",
            address="Atatürk Mah. No:10, Kadıköy / İstanbul",
        )
        if hasattr(disabled_user, "set_password"):
            disabled_user.set_password("GucluParola123!")

        legacy_user = User(
            name="Eski Kullanıcı",
            email="legacy.sec@example.com",
            role="donor",
            is_verified=False,
        )

        admin_user = User(
            name="Vakıf Yöneticisi",
            email="admin.sec@example.com",
            role="admin",
            is_verified=True,
        )
        if hasattr(admin_user, "set_password"):
            admin_user.set_password("AdminParola123!")

        db.session.add_all([disabled_user, legacy_user, admin_user])
        db.session.commit()

        yield {
            "app": app,
            "disabled_id": disabled_user.id,
            "legacy_id": legacy_user.id,
            "admin_id": admin_user.id,
        }

        db.session.remove()
        db.drop_all()


@pytest.fixture
def auth_client(auth_app_ctx):
    return auth_app_ctx["app"].test_client()


def _get_csrf(client):
    resp = client.get("/api/auth/csrf-token")
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def _login(client, email, password):
    token = _get_csrf(client)
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": token},
    )
    return resp


# --- Görev 1: Parolalı giriş/kayıt, şema güncellemesi, demo hash, profil temizleme ---


def test_user_password_hashing_and_to_dict_hides_password_hash(auth_app_ctx):
    with auth_app_ctx["app"].app_context():
        user = User(name="Test Kullanıcı", email="hash.test@example.com", role="donor")
        user.set_password("GizliParola99!")

        assert user.password_hash is not None
        assert user.password_hash != "GizliParola99!"
        assert user.check_password("GizliParola99!") is True
        assert user.check_password("YanlisParola!") is False
        assert user.check_password("") is False

        public_dict = user.to_dict(include_private=False)
        private_dict = user.to_dict(include_private=True)
        assert "password_hash" not in public_dict
        assert "password_hash" not in private_dict


def test_ensure_schema_columns_adds_password_hash_column(tmp_path):
    db_file = tmp_path / "legacy_schema.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name VARCHAR(255) NOT NULL,
            email VARCHAR(255) UNIQUE NOT NULL,
            role VARCHAR(50) NOT NULL,
            is_verified BOOLEAN NOT NULL DEFAULT 0
        )
        """
    )
    conn.commit()
    conn.close()

    app = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-secret-key-schema",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        }
    )
    ensure_schema_columns(app)

    conn = sqlite3.connect(db_file)
    cols = {row[1] for row in conn.execute("PRAGMA table_info(users)").fetchall()}
    conn.close()
    assert "password_hash" in cols


def test_register_requires_valid_email_and_strong_password(auth_app_ctx, auth_client):
    csrf = _get_csrf(auth_client)

    # Parola eksik
    no_pw = auth_client.post(
        "/api/auth/register",
        json={"name": "Ali Veli", "email": "ali@example.com", "role": "donor"},
        headers={"X-CSRF-Token": csrf},
    )
    assert no_pw.status_code == 400

    # Parola 8 karakterden kısa
    short_pw = auth_client.post(
        "/api/auth/register",
        json={
            "name": "Ali Veli",
            "email": "ali@example.com",
            "phone": "0532 111 22 33",
            "role": "donor",
            "notice_read": True,
            "password": "1234567",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert short_pw.status_code == 400

    # Geçersiz e-posta formatı
    bad_email = auth_client.post(
        "/api/auth/register",
        json={
            "name": "Ali Veli",
            "email": "gecersiz-eposta",
            "phone": "0532 111 22 33",
            "role": "donor",
            "notice_read": True,
            "password": "GucluParola123!",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_email.status_code == 400

    bad_domain = auth_client.post(
        "/api/auth/register",
        json={
            "name": "Ali Veli",
            "email": "ali@invalid",
            "phone": "0532 111 22 33",
            "role": "donor",
            "notice_read": True,
            "password": "GucluParola123!",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert bad_domain.status_code == 400

    # Geçerli kayıt
    ok = auth_client.post(
        "/api/auth/register",
        json={
            "name": "Ali Veli",
            "email": "ali.veli@example.com",
            "phone": "0532 111 22 33",
            "role": "donor",
            "notice_read": True,
            "password": "GucluParola123!",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert ok.status_code == 201
    body = ok.get_json()
    assert "password_hash" not in body["user"]

    with auth_app_ctx["app"].app_context():
        user = User.query.filter_by(email="ali.veli@example.com").first()
        assert user is not None
        assert user.password_hash is not None
        assert user.password_hash != "GucluParola123!"
        assert user.check_password("GucluParola123!") is True


def test_login_requires_password_and_hides_user_existence(auth_client):
    csrf = _get_csrf(auth_client)

    # Parolasız giriş reddedilmeli
    no_pw = auth_client.post(
        "/api/auth/login",
        json={"email": "ayse.sec@example.com"},
        headers={"X-CSRF-Token": csrf},
    )
    assert no_pw.status_code == 400

    # Yanlış parola -> 401 genel mesaj
    wrong_pw = _login(auth_client, "ayse.sec@example.com", "YanlisParola123!")
    assert wrong_pw.status_code == 401
    assert wrong_pw.get_json()["error"] == "Telefon, e-posta veya parola hatalı."

    # Var olmayan e-posta -> 401 aynı genel mesaj (kullanıcı varlığını sızdırmaz)
    missing_user = _login(auth_client, "olmayan@example.com", "HerhangiParola123!")
    assert missing_user.status_code == 401
    assert missing_user.get_json()["error"] == "Telefon, e-posta veya parola hatalı."

    # password_hash olmayan eski kullanıcı -> 401 aynı genel mesaj
    legacy_resp = _login(auth_client, "legacy.sec@example.com", "HerhangiParola123!")
    assert legacy_resp.status_code == 401
    assert legacy_resp.get_json()["error"] == "Telefon, e-posta veya parola hatalı."

    # Doğru parola -> 200
    ok = _login(auth_client, "ayse.sec@example.com", "GucluParola123!")
    assert ok.status_code == 200
    assert "password_hash" not in ok.get_json()["user"]


def test_demo_login_assigns_password_hash_for_new_and_legacy_demo_user(auth_app_ctx, auth_client):
    auth_app_ctx["app"].config["ENABLE_DEMO_LOGIN"] = True

    # 1. Yeni demo kullanıcı oluşturulurken password_hash atanmalı
    csrf = _get_csrf(auth_client)
    resp = auth_client.post(
        "/api/auth/demo",
        json={"role": "disabled"},
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    assert "password_hash" not in resp.get_json()["user"]

    with auth_app_ctx["app"].app_context():
        demo_disabled = User.query.filter_by(email="demo_disabled@umutbagi.local").first()
        assert demo_disabled is not None
        assert demo_disabled.password_hash is not None
        assert len(demo_disabled.password_hash) > 20

        # 2. Mevcut demo kullanıcının password_hash'i boşsa da güvenli hash atanmalı
        legacy_demo = User(
            name="Eski Demo Bağışçı",
            email="demo_donor@umutbagi.local",
            role="donor",
            is_verified=False,
        )
        db.session.add(legacy_demo)
        db.session.commit()

    csrf2 = _get_csrf(auth_client)
    resp2 = auth_client.post(
        "/api/auth/demo",
        json={"role": "donor"},
        headers={"X-CSRF-Token": csrf2},
    )
    assert resp2.status_code == 200

    with auth_app_ctx["app"].app_context():
        refreshed = User.query.filter_by(email="demo_donor@umutbagi.local").first()
        assert refreshed.password_hash is not None
        assert len(refreshed.password_hash) > 20


def test_update_profile_can_clear_phone_and_address_explicitly(auth_client):
    login_resp = _login(auth_client, "ayse.sec@example.com", "GucluParola123!")
    assert login_resp.status_code == 200
    csrf = login_resp.get_json()["csrf_token"]

    # Yalnızca phone boş string gönderilirse phone temizlenmeli, address korunmalı
    clear_phone = auth_client.put(
        "/api/auth/profile",
        json={"phone": ""},
        headers={"X-CSRF-Token": csrf},
    )
    assert clear_phone.status_code == 200
    user_data = clear_phone.get_json()["user"]
    assert user_data["phone"] is None
    assert user_data["address"] == "Atatürk Mah. No:10, Kadıköy / İstanbul"

    # Yalnızca address boşluklardan oluşuyorsa address temizlenmeli
    clear_address = auth_client.put(
        "/api/auth/profile",
        json={"address": "   "},
        headers={"X-CSRF-Token": csrf},
    )
    assert clear_address.status_code == 200
    user_data2 = clear_address.get_json()["user"]
    assert user_data2["phone"] is None
    assert user_data2["address"] is None

    # Tekrar güncelleme yapılabilmeli
    restore = auth_client.put(
        "/api/auth/profile",
        json={"phone": "0555 999 88 77"},
        headers={"X-CSRF-Token": csrf},
    )
    assert restore.status_code == 200
    assert restore.get_json()["user"]["phone"] == "0555 999 88 77"
    assert restore.get_json()["user"]["address"] is None


# --- Görev 3: /api/voice/register-parse oturum ve hız sınırı ---


def test_voice_register_parse_requires_valid_server_session(tmp_path):
    db_file = tmp_path / "test_voice_session.db"

    # 1. CSRF aktifken oturumsuz istek 403 döner
    app_csrf = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-secret-voice-session",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "CSRF_ENABLED": True,
        }
    )
    client_csrf = app_csrf.test_client()
    no_session_csrf = client_csrf.post(
        "/api/voice/register-parse",
        json={"transcript": "Ben Ali Kaya, bağışçıyım."},
    )
    assert no_session_csrf.status_code in (401, 403)

    # 2. CSRF kapalı olsa bile sunucu oturumu (session["csrf_token"]) olmadan reddedilmeli
    app_no_csrf = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-secret-voice-session-2",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "CSRF_ENABLED": False,
        }
    )
    client_no_csrf = app_no_csrf.test_client()
    no_session = client_no_csrf.post(
        "/api/voice/register-parse",
        json={"transcript": "Ben Ali Kaya, bağışçıyım."},
    )
    assert no_session.status_code in (401, 403)

    # Oturum başlatıldıktan sonra çalışmalı
    _get_csrf(client_no_csrf)
    with_session = client_no_csrf.post(
        "/api/voice/register-parse",
        json={"transcript": "Ben Ali Kaya, bağışçıyım."},
    )
    assert with_session.status_code == 200


def test_voice_register_parse_rate_limiting_and_reset(tmp_path):
    from app.security import reset_rate_limits

    db_file = tmp_path / "test_voice_ratelimit.db"
    app = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-secret-voice-ratelimit",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "CSRF_ENABLED": True,
            "VOICE_REGISTER_RATE_LIMIT": 3,
            "VOICE_REGISTER_RATE_WINDOW_SECONDS": 60,
        }
    )
    client = app.test_client()
    csrf = _get_csrf(client)

    for _ in range(3):
        ok_resp = client.post(
            "/api/voice/register-parse",
            json={"transcript": "Ben Zeynep Yılmaz, ihtiyaç sahibiyim."},
            headers={"X-CSRF-Token": csrf},
        )
        assert ok_resp.status_code == 200

    limited = client.post(
        "/api/voice/register-parse",
        json={"transcript": "Ben Zeynep Yılmaz, ihtiyaç sahibiyim."},
        headers={"X-CSRF-Token": csrf},
    )
    assert limited.status_code == 429
    assert "Retry-After" in limited.headers

    # Testlerde sıfırlanabilmeli
    reset_rate_limits(app)
    after_reset = client.post(
        "/api/voice/register-parse",
        json={"transcript": "Ben Zeynep Yılmaz, ihtiyaç sahibiyim."},
        headers={"X-CSRF-Token": csrf},
    )
    assert after_reset.status_code == 200


# --- Görev 4: SECRET_KEY, SESSION_COOKIE_SECURE ve admin_required HTML 403 ---


@pytest.mark.parametrize("weak_key", ["dev-secret-key-change-me", "change-me-to-a-secure-key", ""])
def test_secret_key_rejected_in_production(monkeypatch, tmp_path, weak_key):
    db_file = tmp_path / "test_prod_secret.db"
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", weak_key)
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")

    with pytest.raises(RuntimeError):
        create_app()


def test_secret_key_allowed_in_production_when_strong_and_in_dev_or_testing(monkeypatch, tmp_path):
    db_file = tmp_path / "test_env_secret.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")

    # Üretimde güçlü anahtar kabul edilir
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "super-strong-production-secret-key-2026-xyz")
    prod_app = create_app()
    assert prod_app.config["SECRET_KEY"] == "super-strong-production-secret-key-2026-xyz"

    # Development ortamında varsayılan anahtar uygulamayı çökertmez
    monkeypatch.setenv("FLASK_ENV", "development")
    monkeypatch.setenv("SECRET_KEY", "change-me-to-a-secure-key")
    dev_app = create_app()
    assert dev_app.config["SECRET_KEY"] == "change-me-to-a-secure-key"

    # TESTING modunda test_config desteklenir
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("SECRET_KEY", "dev-secret-key-change-me")
    test_app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    assert test_app.config["TESTING"] is True


def test_session_cookie_secure_configuration(monkeypatch, tmp_path):
    db_file = tmp_path / "test_cookie_secure.db"
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_file}")
    monkeypatch.setenv("SECRET_KEY", "super-strong-production-secret-key-2026-xyz")

    # Üretimde varsayılan True
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    prod_app = create_app()
    assert prod_app.config["SESSION_COOKIE_SECURE"] is True

    # Üretimde ortam değişkeniyle False yapılabilir
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "false")
    prod_override = create_app()
    assert prod_override.config["SESSION_COOKIE_SECURE"] is False

    # Development'ta varsayılan False
    monkeypatch.setenv("FLASK_ENV", "development")
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    dev_app = create_app()
    assert dev_app.config["SESSION_COOKIE_SECURE"] is False

    # Development'ta ortam değişkeniyle True yapılabilir
    monkeypatch.setenv("SESSION_COOKIE_SECURE", "true")
    dev_override = create_app()
    assert dev_override.config["SESSION_COOKIE_SECURE"] is True

    # TESTING'de varsayılan False
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.delenv("SESSION_COOKIE_SECURE", raising=False)
    test_app = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    assert test_app.config["SESSION_COOKIE_SECURE"] is False


def test_admin_required_returns_html_403_for_pages_and_json_403_for_api(auth_client):
    login_resp = _login(auth_client, "ayse.sec@example.com", "GucluParola123!")
    assert login_resp.status_code == 200

    # HTML sayfası için güvenli HTML 403 dönmeli (ham JSON değil)
    page_resp = auth_client.get("/admin", headers={"Accept": "text/html"})
    assert page_resp.status_code == 403
    assert "text/html" in page_resp.content_type
    assert b"<html" in page_resp.data.lower()
    assert page_resp.get_json(silent=True) is None

    # /api/* uç noktası için JSON 403 kalmalı
    api_resp = auth_client.get("/api/admin/reports")
    assert api_resp.status_code == 403
    assert api_resp.is_json
    assert "error" in api_resp.get_json()
