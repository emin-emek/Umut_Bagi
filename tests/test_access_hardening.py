"""Giriş ve kayıt sınırı, vekil arkasında istemci IP'si ve CORS testleri."""
import hashlib
import pytest

from app import create_app, db, security
from app.models import User
from app.proxy import parse_trusted_proxies, resolve_client_ip
from app.security import reset_rate_limits

PROXIES = parse_trusted_proxies("private,cloudflare")
PASSWORD = "DogruParola123!"
CF_IP = "172.68.10.20"


@pytest.fixture
def make_app(tmp_path):
    apps = []

    def factory(**config):
        app = create_app(
            {
                "TESTING": True,
                "SECRET_KEY": "access-hardening-secret-key-123",
                "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / f'h{len(apps)}.db'}",
                "CSRF_ENABLED": False,
                "LOGIN_RATE_LIMIT": 3,
                "TRUSTED_PROXIES": "private,cloudflare",
                **config,
            }
        )
        with app.app_context():
            db.create_all()
            for name in ("a", "b"):
                user = User(name=name, email=f"{name}@example.com", role="donor")
                user.set_password(PASSWORD)
                db.session.add(user)
            db.session.commit()
        apps.append(app)
        return app

    yield factory
    for app in apps:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


def _login(app, email="a@example.com", password="yanlis-parola", xff=None):
    headers = {"X-Forwarded-For": xff} if xff else {}
    return app.test_client().post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers=headers,
        environ_base={"REMOTE_ADDR": "10.0.0.5"},
    )


def test_login_blocked_after_failures_even_with_correct_password(make_app):
    app = make_app()
    assert [_login(app, xff="203.0.113.1").status_code for _ in range(3)] == [401] * 3
    blocked = _login(app, password=PASSWORD, xff="203.0.113.1")
    assert blocked.status_code == 429
    assert 0 < int(blocked.headers["Retry-After"]) <= 901
    assert "dakika" in blocked.get_json()["error"]

    # Aynı kişi başka IP'den, başkası aynı IP'den girebilir
    assert _login(app, password=PASSWORD, xff="203.0.113.2").status_code == 200
    assert _login(app, "b@example.com", PASSWORD, xff="203.0.113.1").status_code == 200

    reset_rate_limits(app, "login")
    assert _login(app, password=PASSWORD, xff="203.0.113.1").status_code == 200


def test_email_case_does_not_bypass_limit(make_app):
    app = make_app()
    for email in ("a@example.com", "A@example.com", " a@EXAMPLE.com "):
        assert _login(app, email, xff="203.0.113.1").status_code == 401
    assert _login(app, "A@Example.com", xff="203.0.113.1").status_code == 429


def test_successful_logins_do_not_count_and_clear_failures(make_app):
    app = make_app()
    for _ in range(20):
        assert _login(app, password=PASSWORD, xff="203.0.113.1").status_code == 200
    for _ in range(3):
        assert _login(app, xff="203.0.113.1").status_code == 401
        assert _login(app, xff="203.0.113.1").status_code == 401
        assert _login(app, password=PASSWORD, xff="203.0.113.1").status_code == 200


def test_own_successful_login_does_not_reset_ip_limit(make_app):
    app = make_app()
    codes = []
    for i in range(20):
        codes.append(_login(app, f"kurban{i}@example.com", xff="203.0.113.1").status_code)
        _login(app, "b@example.com", PASSWORD, xff="203.0.113.1")
    assert codes == [401] * 15 + [429] * 5


def test_account_limit_covers_many_ips(make_app):
    app = make_app()
    codes = [_login(app, xff=f"203.0.113.{i}").status_code for i in range(1, 18)]
    assert codes == [401] * 15 + [429] * 2


def test_spoofed_forwarded_for_does_not_bypass_limit(make_app):
    app = make_app()
    codes = [_login(app, xff=f"8.8.8.{i}, 203.0.113.1, {CF_IP}").status_code for i in range(4)]
    assert codes == [401, 401, 401, 429]


def test_expired_keys_are_pruned(make_app, monkeypatch):
    app = make_app()
    now = [1000.0]
    monkeypatch.setattr(security.time, "monotonic", lambda: now[0])
    monkeypatch.setattr(security, "_PRUNE_KEY_THRESHOLD", 5)
    for i in range(4):
        _login(app, f"x{i}@example.com", xff=f"203.0.113.{i}")
    assert len(app.extensions["rate_limit_buckets"]["login"]) == 12
    now[0] += 1000
    _login(app, xff="203.0.113.9")
    assert len(app.extensions["rate_limit_buckets"]["login"]) == 3


def _register(app, email, xff="203.0.113.1", **overrides):
    # Her e-posta için ayrı ama değişmeyen bir telefon
    phone = f"05{int(hashlib.sha256(email.encode()).hexdigest(), 16) % 10**9:09d}"
    payload = {"name": "Yeni Kisi", "email": email, "phone": phone, "role": "donor", "password": PASSWORD,
               "notice_read": True, **overrides}
    return app.test_client().post(
        "/api/auth/register",
        json=payload,
        headers={"X-Forwarded-For": xff},
        environ_base={"REMOTE_ADDR": "10.0.0.5"},
    )


def test_registration_limited_per_network(make_app):
    app = make_app(REGISTER_RATE_LIMIT=2)
    # Biçim hataları ve kullanımda olan e-posta yeni hesap hakkından düşmez
    assert _register(app, "gecersiz").status_code == 400
    assert _register(app, "a@example.com").status_code == 400
    assert [_register(app, f"n{i}@example.com").status_code for i in range(3)] == [201, 201, 429]
    with app.app_context():
        assert User.query.filter_by(email="n2@example.com").first() is None

    blocked = _register(app, "n3@example.com")
    assert 0 < int(blocked.headers["Retry-After"]) <= 3601
    assert "dakika" in blocked.get_json()["error"]
    assert _register(app, "n4@example.com", xff="203.0.113.2").status_code == 201


def test_registered_email_scanning_is_limited(make_app):
    app = make_app(REGISTER_RATE_LIMIT=1)
    codes = [_register(app, "a@example.com").status_code for _ in range(6)]
    assert codes == [400] * 5 + [429]


def test_ipv6_addresses_in_same_network_share_limits(make_app):
    app = make_app(REGISTER_RATE_LIMIT=1)
    assert _register(app, "v1@example.com", xff="2001:db8:1:2::1").status_code == 201
    assert _register(app, "v2@example.com", xff="2001:db8:1:2:ffff::9").status_code == 429
    assert _register(app, "v3@example.com", xff="2001:db8:1:3::1").status_code == 201
    codes = [_login(app, xff=f"2001:db8:1:2::{i}").status_code for i in range(1, 5)]
    assert codes == [401, 401, 401, 429]


@pytest.mark.parametrize(
    "remote, forwarded, expected",
    [
        ("10.0.0.5", None, "10.0.0.5"),
        ("10.0.0.5", "203.0.113.1", "203.0.113.1"),
        ("10.0.0.5", f"203.0.113.1, {CF_IP}, 10.1.2.3", "203.0.113.1"),
        ("10.0.0.5", f"1.1.1.1, 203.0.113.1, {CF_IP}", "203.0.113.1"),
        ("::ffff:10.0.0.5", "2001:db8::7", "2001:db8::7"),
        # Doğrudan bağlanan yabancı istemcinin başlığına güvenilmez
        ("198.51.100.4", "1.2.3.4", "198.51.100.4"),
        ("10.0.0.5", "203.0.113.1, bozuk-deger", "10.0.0.5"),
        (None, "1.2.3.4", None),
    ],
)
def test_resolve_client_ip(remote, forwarded, expected):
    assert resolve_client_ip(remote, forwarded, PROXIES) == expected


def test_forwarded_for_ignored_without_trusted_proxies(make_app):
    app = make_app(TRUSTED_PROXIES="none")
    codes = [_login(app, xff=f"203.0.113.{i}").status_code for i in range(4)]
    assert codes == [401, 401, 401, 429]


def test_invalid_trusted_proxies_fails_at_startup(make_app):
    with pytest.raises(RuntimeError, match="TRUSTED_PROXIES"):
        make_app(TRUSTED_PROXIES="privat")


def _allowed_origin(app, origin):
    return app.test_client().get("/api/listings", headers={"Origin": origin}).headers.get(
        "Access-Control-Allow-Origin"
    )


def test_cors_closed_by_default_and_limited_to_listed_origins(make_app):
    assert _allowed_origin(make_app(ALLOWED_ORIGINS=""), "https://kotu.example") is None
    app = make_app(ALLOWED_ORIGINS="https://umutbagi.org/, https://www.umutbagi.org")
    assert _allowed_origin(app, "https://umutbagi.org") == "https://umutbagi.org"
    assert _allowed_origin(app, "https://kotu.example") is None


def test_production_defaults(make_app, monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.delenv("TRUSTED_PROXIES", raising=False)
    app = create_app({"TESTING": True, "SECRET_KEY": "production-like-secret-key-123"})
    assert app.config["TRUSTED_PROXIES"] == "private,cloudflare"
    assert _allowed_origin(make_app(ALLOWED_ORIGINS="*"), "https://kotu.example") is None
