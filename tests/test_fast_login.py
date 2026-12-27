"""Turkcell Hızlı Giriş ile giriş, kayıt ve hesap eşleştirme testleri."""
import base64
import json
import time
from urllib.parse import parse_qs, urlparse

import pytest

from app import create_app, db, ensure_schema_columns
from app.models import Listing, User
from app.models.report import AuditLog
from app.services import fast_login

PASSWORD = "GucluParola123!"
ADDRESS = "Umut Mah. 5. Sok. No: 3, Konak/İzmir"
DEMO, OTHER_DEMO = fast_login.DEMO_PHONES
PHONE = "0532 123 45 67"
REAL = {
    "HIZLI_GIRIS_CLIENT_ID": "site-kimligi", "HIZLI_GIRIS_CLIENT_SECRET": "gizli",
    "HIZLI_GIRIS_USERINFO_URL": "https://ornek.test/userinfo",
    "HIZLI_GIRIS_REDIRECT_URI": "https://umutbagi.test/hizli-giris/donus",
}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "development")
    app = create_app({
        "TESTING": True, "SECRET_KEY": "h" * 40, "CSRF_ENABLED": False, "ENABLE_DEMO_LOGIN": True,
        "HIZLI_GIRIS_DEMO_ENABLED": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'h.db'}",
        "FAST_LOGIN_RATE_LIMIT": 100,
    })
    ensure_schema_columns(app)
    with app.app_context():
        yield app
        db.session.remove()


def _result(response):
    assert response.status_code == 302, response.status_code
    return parse_qs(urlparse(response.location).query).get("hizli", [None])[0]


def _demo_login(client, phone=DEMO, answer="yes"):
    assert client.post("/hizli-giris/basla").location.endswith("/hizli-giris/deneme")
    approved = client.post("/hizli-giris/deneme", data={"phone": phone, "answer": answer})
    return _result(client.get(approved.location))


def _register(client, **overrides):
    payload = {"name": "Ayşe Demir", "role": "disabled", "address": ADDRESS, "notice_read": True,
               "health_consent": True, "auto_login": True, "fast_login": True, **overrides}
    return client.post("/api/auth/register", json=payload)


def _add_user(phone=PHONE, role="donor", password=PASSWORD):
    user = User(name="Mehmet Kaya", login_phone=phone, phone=phone, role=role, is_verified=False)
    user.set_password(password)
    db.session.add(user)
    db.session.commit()
    return user.id


# --- Kayıt ve giriş ---


def test_new_person_registers_without_a_password_and_signs_in_again(app):
    client = app.test_client()
    assert _demo_login(client) == "kayit"
    page = client.get("/auth/view?hizli=kayit")
    html = page.get_data(as_text=True)
    assert f'data-verified-phone="{DEMO}"' in html and 'id="register-password"' not in html
    assert page.headers["Cache-Control"] == "no-store"

    # İstekteki numaraya değil, doğrulanan numaraya bakılır
    response = _register(client, phone=PHONE)
    assert response.status_code == 201
    assert response.get_json()["user"]["phone"] == DEMO and response.get_json()["user"]["phone_verified"] is True
    user = User.query.one()
    assert user.login_phone == DEMO and user.password_hash is None and user.phone_verified_at

    again = app.test_client()
    assert _demo_login(again) == "tamam"
    assert again.get("/api/auth/me").get_json()["user"]["id"] == user.id
    # Parolasız hesaba boş veya rastgele parolayla girilemez
    for password in ("", "None", PASSWORD):
        attempt = app.test_client().post("/api/auth/login", json={"identifier": DEMO, "password": password})
        assert attempt.status_code in (400, 401)


def test_verified_number_can_open_only_one_account(app):
    client = app.test_client()
    _demo_login(client)
    assert _register(client).status_code == 201
    assert _register(client).status_code == 401  # Doğrulama bir kez kullanılır


def test_registration_rules_still_apply(app):
    client = app.test_client()
    _demo_login(client)
    assert _register(client, role="admin").status_code == 403
    assert _register(client, address="").status_code == 400
    assert _register(client, health_consent=False).status_code == 400
    assert _register(client, notice_read=False).status_code == 400
    assert User.query.count() == 0
    # Hızlı Giriş yapmadan parolasız kayıt olunamaz
    assert _register(app.test_client(), phone=PHONE).status_code == 401
    assert _register(app.test_client(), phone=PHONE, fast_login=False).status_code == 400


def test_mistyped_number_does_not_open_the_account_to_its_real_owner(app):
    """Kişi kayıtta numarasını yanlış yazdıysa numaranın gerçek sahibi adını, adresini ve hesabını göremez."""
    writer = app.test_client()
    assert _register(writer, phone=DEMO, password=PASSWORD, fast_login=False).status_code == 201
    user_id = User.query.one().id

    owner = app.test_client()
    assert _demo_login(owner) == "hesap"
    assert owner.get("/api/auth/me").status_code == 401
    page = owner.get("/auth/view?hizli=hesap")
    html = page.get_data(as_text=True)
    assert "Bu hesap sizin mi?" in html and page.headers["Cache-Control"] == "no-store"
    assert "Ayşe" not in html and "Umut Mah" not in html
    assert _result(owner.post("/hizli-giris/hesabim-var", data={"password": "yanlis-parola"})) == "yanlis"
    assert owner.get("/api/auth/me").status_code == 401

    # Numaranın sahibi kendi hesabını açar; diğer hesap ve oturumu durur, sahibine haber verilir
    assert _result(owner.post("/hizli-giris/hesap-benim-degil")) == "kayit"
    assert _register(owner, name="Zeynep Kaya", role="donor").status_code == 201
    assert User.query.filter_by(login_phone=DEMO).one().name == "Zeynep Kaya"
    me = writer.get("/api/auth/me").get_json()["user"]
    assert me["id"] == user_id and me["phone"] is None and me["unread_notifications"] == 1
    assert AuditLog.query.filter_by(action="phone_released").count() == 1

    # Hesabın sahibi parolasıyla doğru numarasını yazınca o numarayla yeniden girebilir
    assert writer.put("/api/auth/profile", json={"phone": PHONE}).status_code == 403
    assert writer.put("/api/auth/profile", json={"phone": PHONE, "current_password": PASSWORD}).status_code == 200
    again = app.test_client().post("/api/auth/login", json={"identifier": PHONE, "password": PASSWORD})
    assert again.status_code == 200


def test_released_number_is_removed_from_waiting_listings(app):
    user_id = _add_user(phone=DEMO, role="disabled")
    listing = Listing(title="Baston", description="d", category="Medikal", listing_type="need", created_by=user_id,
                      contact_phone=DEMO, contact_address=ADDRESS)
    db.session.add(listing)
    db.session.commit()
    owner = app.test_client()
    _demo_login(owner)
    owner.post("/hizli-giris/hesap-benim-degil")
    assert db.session.get(Listing, listing.id).contact_phone is None
    assert db.session.get(Listing, listing.id).contact_address == ADDRESS


def test_account_owner_verifies_the_number_with_the_password_once(app):
    user_id = _add_user(phone=DEMO)
    client = app.test_client()
    assert _demo_login(client) == "hesap"
    assert _result(client.post("/hizli-giris/hesabim-var", data={"password": PASSWORD})) == "tamam"
    assert client.get("/api/auth/me").get_json()["user"]["id"] == user_id
    assert AuditLog.query.filter_by(action="phone_verified").count() == 1
    # Sonraki girişte parola sorulmaz; parola da çalışmaya devam eder
    assert _demo_login(app.test_client()) == "tamam"
    assert app.test_client().post("/api/auth/login", json={"identifier": DEMO, "password": PASSWORD}).status_code == 200


def test_claim_steps_need_a_verified_number(app, monkeypatch):
    _add_user(phone=DEMO)
    stranger = app.test_client()
    for step in ("hesabim-var", "hesap-benim-degil"):
        assert _result(stranger.post(f"/hizli-giris/{step}", data={"password": PASSWORD})) == "hata"
    assert "Bu hesap sizin mi?" not in stranger.get("/auth/view?hizli=hesap").get_data(as_text=True)
    client = app.test_client()
    _demo_login(client)
    real_time = time.time
    monkeypatch.setattr("app.services.fast_login.time.time", lambda: real_time() + 601)
    assert _result(client.post("/hizli-giris/hesap-benim-degil")) == "hata"
    assert User.query.one().login_phone == DEMO


def test_claim_password_guesses_are_limited(app):
    app.config["LOGIN_RATE_LIMIT"] = 3
    _add_user(phone=DEMO)
    client = app.test_client()
    _demo_login(client)
    codes = [client.post("/hizli-giris/hesabim-var", data={"password": "yanlis"}).status_code for _ in range(4)]
    assert codes == [302, 302, 302, 429]


def test_number_without_a_password_only_changes_through_verification(app):
    client = app.test_client()
    _demo_login(client)
    _register(client)
    # Yanlış yazılan numara, parolasız hesabı o numaranın sahibine açardı
    assert client.put("/api/auth/profile", json={"phone": PHONE}).status_code == 409
    assert client.put("/api/auth/profile", json={"phone": DEMO}).get_json()["user"]["phone_verified"] is True

    new_number = fast_login.DEMO_PHONES[1]
    assert _change_number(client, new_number) == "tamam"
    user = client.get("/api/auth/me").get_json()["user"]
    assert user["phone"] == new_number and user["phone_verified"] is True
    assert User.query.one().login_phone == new_number
    assert AuditLog.query.filter_by(action="phone_changed").count() == 1


def test_number_change_cannot_take_or_open_another_account(app):
    client = app.test_client()
    _demo_login(client)
    _register(client)
    other = fast_login.DEMO_PHONES[1]
    _add_user(phone=other)
    assert _change_number(client, other) == "dolu"
    assert client.get("/api/auth/me").get_json()["user"]["phone"] == DEMO

    # Onay beklerken çıkış yapıldıysa numara ne değişir ne de giriş yaptırır
    client.post("/hizli-giris/numara-degistir")
    client.post("/api/auth/logout")
    assert client.post("/hizli-giris/deneme", data={"answer": "yes", "phone": other}).status_code == 302
    assert client.get("/api/auth/me").status_code == 401
    assert app.test_client().post("/hizli-giris/numara-degistir").status_code == 302


def _change_number(client, phone):
    assert client.post("/hizli-giris/numara-degistir").status_code == 302
    response = client.post("/hizli-giris/deneme", data={"answer": "yes", "phone": phone}, follow_redirects=True)
    assert response.request.path == "/hesabim"
    return response.request.args["numara"]


def test_admin_cannot_skip_the_second_step(app):
    _add_user(phone=DEMO, role="admin")
    client = app.test_client()
    assert _demo_login(client) == "yonetici"
    assert client.get("/api/auth/me").status_code == 401


# --- İsteğin bu tarayıcıya ait olması ---


def test_callback_needs_the_request_started_in_this_browser(app):
    victim, attacker = app.test_client(), app.test_client()
    attacker.post("/hizli-giris/basla")
    link = attacker.post("/hizli-giris/deneme", data={"phone": DEMO, "answer": "yes"}).location
    victim.post("/hizli-giris/basla")
    assert _result(victim.get(link)) == "hata"
    assert _result(app.test_client().get(link)) == "hata"
    # Aynı dönüş adresi ikinci kez kullanılamaz
    assert _result(attacker.get(link)) == "kayit"
    assert _result(attacker.get(link)) == "hata"


def test_request_expires_and_can_be_cancelled(app, monkeypatch):
    client = app.test_client()
    assert _demo_login(client, answer="no") == "iptal"
    assert _demo_login(client, phone=PHONE) == "iptal"  # Listede olmayan numara seçilemez
    client.post("/hizli-giris/basla")
    link = client.post("/hizli-giris/deneme", data={"phone": DEMO, "answer": "yes"}).location
    real_time = time.time
    monkeypatch.setattr("app.services.fast_login.time.time", lambda: real_time() + 601)
    assert _result(client.get(link)) == "hata"


def test_unknown_result_is_not_written_to_the_page(app):
    html = app.test_client().get("/auth/view?hizli=<b>merhaba</b>").get_data(as_text=True)
    assert "merhaba" not in html and "fast-login-message" not in html


# --- Deneme nerede çalışır ---


@pytest.mark.parametrize("change", ["production", "no_demo_login", "off"])
def test_demo_is_never_available_on_a_live_site(app, monkeypatch, change):
    if change == "production":
        monkeypatch.setenv("FLASK_ENV", "production")
    else:
        app.config["ENABLE_DEMO_LOGIN" if change == "no_demo_login" else "HIZLI_GIRIS_DEMO_ENABLED"] = False
    client = app.test_client()
    assert client.post("/hizli-giris/basla").status_code == 404
    assert client.get("/hizli-giris/deneme").status_code == 404
    assert client.get("/hizli-giris/donus?code=a&state=b").status_code == 404
    assert "hizli-giris" not in client.get("/auth/view").get_data(as_text=True)


def test_demo_page_says_it_is_not_turkcell(app):
    client = app.test_client()
    client.post("/hizli-giris/basla")
    html = client.get("/hizli-giris/deneme").get_data(as_text=True)
    assert "Turkcell'in sayfası değildir" in html
    main = html.split("<main")[1].split("</main>")[0]
    assert 'type="text"' not in main and 'type="tel"' not in main and 'type="password"' not in main


def test_start_requires_csrf_token(app):
    app.config["CSRF_ENABLED"] = True
    assert app.test_client().post("/hizli-giris/basla").status_code == 403


# --- Gerçek servis ---


@pytest.fixture
def turkcell(app, monkeypatch):
    """Turkcell'in cevaplarını taklit eder; `answers` ile bozulabilir."""
    app.config.update(REAL)
    answers = {"claims": {}, "info": {}, "calls": []}

    def fake_request(url, authorization, form=None):
        answers["calls"].append((url, authorization, form))
        if form is not None:
            claims = {"sub": "kisi-1", "aud": "site-kimligi", "nonce": answers["nonce"], "exp": time.time() + 60,
                      **answers["claims"]}
            body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
            return {"access_token": "erisim", "id_token": f"baslik.{body}.imza"}
        return {"sub": "kisi-1", "phone_number": "905321234567", "phone_number_verified": True, **answers["info"]}

    monkeypatch.setattr(fast_login, "_request", fake_request)

    def login(client):
        target = urlparse(client.post("/hizli-giris/basla").location)
        query = {key: value[0] for key, value in parse_qs(target.query).items()}
        answers["nonce"], answers["query"], answers["host"] = query["nonce"], query, target.netloc
        return _result(client.get(f"/hizli-giris/donus?code=kod&state={query['state']}"))

    answers["login"] = login
    return answers


def test_real_service_flow(app, turkcell):
    user_id = _add_user()
    client = app.test_client()
    assert turkcell["login"](client) == "hesap"
    client.post("/hizli-giris/hesabim-var", data={"password": PASSWORD})
    assert client.get("/api/auth/me").get_json()["user"]["id"] == user_id
    assert turkcell["host"] == "hizligiris.com.tr"
    # Yalnızca telefon numarası istenir
    assert turkcell["query"]["scope"] == "openid phone"
    assert turkcell["query"]["redirect_uri"] == REAL["HIZLI_GIRIS_REDIRECT_URI"]
    token_call, info_call = turkcell["calls"]
    assert base64.b64decode(token_call[1].removeprefix("Basic ")) == b"site-kimligi:gizli"
    assert token_call[2]["code"] == "kod" and info_call[1] == "Bearer erisim"
    # Gerçek servis bağlıyken deneme ekranı kapanır
    assert client.get("/hizli-giris/deneme").status_code == 404


@pytest.mark.parametrize("part,change", [
    ("claims", {"nonce": "baska"}), ("claims", {"nonce": None}), ("claims", {"aud": "baska-site"}),
    ("claims", {"exp": 1}), ("claims", {"sub": "baska-kisi"}), ("claims", {"sub": None}),
    ("info", {"phone_number_verified": False}), ("info", {"phone_number_verified": None}),
    ("info", {"phone_number": None}), ("info", {"phone_number": "4915112345678"}), ("info", {"sub": None}),
])
def test_suspicious_answers_do_not_sign_anyone_in(app, turkcell, part, change):
    _add_user()
    turkcell[part].update(change)
    client = app.test_client()
    assert turkcell["login"](client) == "hata"
    assert client.get("/api/auth/me").status_code == 401
    assert User.query.one().phone_verified_at is None


def test_service_outage_is_reported_without_an_error_page(app, turkcell, monkeypatch):
    def outage(*args, **kwargs):
        raise fast_login.FastLoginError("kapalı")
    monkeypatch.setattr(fast_login, "_request", outage)
    assert turkcell["login"](app.test_client()) == "hata"


def test_half_configured_service_is_refused(tmp_path):
    with pytest.raises(RuntimeError, match="HIZLI_GIRIS_USERINFO_URL"):
        create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'y.db'}",
                    "HIZLI_GIRIS_CLIENT_ID": "a", "HIZLI_GIRIS_CLIENT_SECRET": "b"})
