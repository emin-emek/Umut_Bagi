"""Telefonla kayıt/giriş, sesli kayıtta adres ayrıştırma ve users tablosunun yükseltilmesi."""
import sqlite3

import pytest

from app import create_app, db, ensure_schema_columns
from app.models.listing import Listing
from app.models.user import User
from app.services.phone import normalize_mobile
from app.services.voice_assistant import clean_spoken_address, parse_registration_answer

PASSWORD = "GucluParola123!"
ADDRESS = "Umut Mah. 5. Sok. No: 3, Konak/İzmir"


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        "TESTING": True, "SECRET_KEY": "t" * 40, "WTF_CSRF_ENABLED": False,
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'kayit.db'}",
    })
    ensure_schema_columns(app)
    with app.app_context():
        yield app
        db.session.remove()


def _post(client, url, **payload):
    token = client.get("/api/auth/csrf-token").get_json()["csrf_token"]
    return client.post(url, json=payload, headers={"X-CSRF-Token": token})


def _register(app, **overrides):
    payload = {"name": "Ayşe Demir", "phone": "0532 123 45 67", "address": ADDRESS, "role": "disabled",
               "password": PASSWORD, "notice_read": True, "health_consent": True, **overrides}
    return _post(app.test_client(), "/api/auth/register", **payload)


def test_register_and_login_with_phone_only(app):
    response = _register(app)
    assert response.status_code == 201
    assert response.get_json()["user"]["email"] is None
    for written in ("05321234567", "+90 532 123 45 67", "532 123 4567"):
        assert _post(app.test_client(), "/api/auth/login", identifier=written, password=PASSWORD).status_code == 200
    assert _post(app.test_client(), "/api/auth/login", identifier="0532 123 45 68", password=PASSWORD).status_code == 401
    # E-postasız ikinci kişi de kaydolabilir; aynı numara iki hesap açamaz
    assert _register(app, phone="0532 123 45 68").status_code == 201
    assert _register(app, phone="+905321234567").status_code == 400


def test_email_login_still_works(app):
    assert _register(app, email="Ayse@Example.com").status_code == 201
    assert _post(app.test_client(), "/api/auth/login", identifier="ayse@example.com", password=PASSWORD).status_code == 200


@pytest.mark.parametrize("overrides", [{"phone": ""}, {"phone": "123"}, {"address": ""}, {"address": "İzmir"}])
def test_need_owner_must_give_phone_and_address(app, overrides):
    assert _register(app, **overrides).status_code == 400
    assert User.query.count() == 0


def test_donor_address_is_neither_required_nor_stored(app):
    assert _register(app, role="donor", health_consent=False).status_code == 201
    assert User.query.one().address is None


def test_login_phone_cannot_be_cleared_or_taken(app):
    _register(app, phone="0532 000 00 01")
    client = app.test_client()
    _register(app, phone="0532 000 00 02")
    csrf = _post(client, "/api/auth/login", identifier="05320000002", password=PASSWORD).get_json()["csrf_token"]
    put = lambda phone: client.put("/api/auth/profile", json={"phone": phone, "current_password": PASSWORD},
                                   headers={"X-CSRF-Token": csrf}).status_code
    assert [put(""), put("0532 000 00 01"), put("0532 000 00 03")] == [400, 400, 200]
    assert _post(app.test_client(), "/api/auth/login", identifier="05320000003", password=PASSWORD).status_code == 200


@pytest.mark.parametrize("value", [None, 5, "", "0212 123 45 67", "abc05321234567", "0532 123 45 678"])
def test_invalid_mobile_numbers(value):
    assert normalize_mobile(value) is None


@pytest.mark.parametrize("field,spoken,expected", [
    ("role", "ihtiyacım var", "disabled"),
    ("role", "destek ihtiyacım var", "disabled"),
    ("role", "destek olacağım", "donor"),
    ("role", "bir ihtiyacı karşılamak istiyorum", "donor"),
    ("role", "bilmiyorum", None),
    ("name", "benim adım ayşe nur demir", "Ayşe Nur Demir"),
    ("name", "Umut Bağış", "Umut Bağış"),
    ("name", "Ayşe", None),
    ("phone", "sıfır beş yüz otuz iki yüz yirmi üç kırk beş altmış yedi", "0532 123 45 67"),
    ("phone", "0532 123", None),
    ("place", "İzmir Konak'ta yaşıyorum", "Konak/İzmir"),
    ("place", "kadirli osmaniye", "Kadirli/Osmaniye"),
    ("place", "İzmir'de yaşıyorum", None),
    ("street", "adresim Hastane Mahallesi 5. Sokak numara on iki daire dört", "Hastane Mahallesi 5. Sokak No: 12 Daire: 4"),
])
def test_voice_answer_fills_only_the_asked_field(field, spoken, expected):
    value, message = parse_registration_answer(field, spoken)
    assert value == expected
    assert bool(message) is (expected is None)


def test_password_is_never_accepted_by_the_voice_endpoint(app):
    assert _post(app.test_client(), "/api/voice/register-parse", field="password", transcript="1 2 3").status_code == 400


@pytest.mark.parametrize("password,status", [
    ("12345678", 400), ("98765432", 400), ("11111111", 400), ("32123456", 400), ("48151623", 201),
])
def test_guessable_numeric_passwords_are_refused(app, password, status):
    assert _register(app, password=password).status_code == status


def test_spoken_address_numbers():
    assert clean_spoken_address("adres, numara yüz yirmi beş kat iki") == "adres, No: 125 Kat: 2"
    assert clean_spoken_address("Beşinci Sokak no 7") == "Beşinci Sokak No: 7"


def test_first_version_database_is_upgraded_without_losing_records(tmp_path):
    path = tmp_path / "eski.db"
    connection = sqlite3.connect(path)
    connection.executescript("""
        CREATE TABLE users (id INTEGER PRIMARY KEY AUTOINCREMENT, name VARCHAR(255) NOT NULL,
            email VARCHAR(255) NOT NULL UNIQUE, role VARCHAR(50) NOT NULL, is_verified BOOLEAN NOT NULL,
            disability_summary TEXT, disability_percentage INTEGER, disability_group VARCHAR(100),
            tc_hash VARCHAR(64) UNIQUE, report_expiry_date DATE,
            CONSTRAINT check_user_role CHECK (role IN ('disabled', 'donor')));
        CREATE TABLE listings (id INTEGER PRIMARY KEY AUTOINCREMENT, title VARCHAR(255) NOT NULL,
            description TEXT NOT NULL, category VARCHAR(100) NOT NULL, status VARCHAR(50) NOT NULL,
            listing_type VARCHAR(50) NOT NULL DEFAULT 'donation', city VARCHAR(100), district VARCHAR(100),
            image_url VARCHAR(255), claimer_name VARCHAR(150), claimer_phone VARCHAR(20), claimer_address TEXT,
            contact_phone VARCHAR(20), contact_address TEXT,
            created_by INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
            matched_donor_id INTEGER REFERENCES users (id) ON DELETE SET NULL);
        INSERT INTO users (id, name, email, role, is_verified) VALUES (7, 'Eski Üye', 'eski@example.com', 'donor', 0);
        INSERT INTO listings (id, title, description, category, status, created_by)
            VALUES (3, 'Baston', 'Az kullanıldı', 'Medikal', 'open', 7);
    """)
    connection.close()
    app = create_app({"TESTING": True, "SECRET_KEY": "t" * 40, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}"})
    ensure_schema_columns(app)
    ensure_schema_columns(app)  # İkinci açılışta yeniden çalışması zarar vermez
    with app.app_context():
        assert db.session.get(User, 7).email == "eski@example.com"
        assert db.session.get(Listing, 3).creator.name == "Eski Üye"
        db.session.add(User(name="Yönetici", email="y@example.com", role="admin", is_verified=True))
        db.session.add(User(name="Telefonlu", login_phone="0532 123 45 67", role="donor", is_verified=False))
        db.session.commit()
        db.session.add(User(name="Aynı", login_phone="0532 123 45 67", role="donor", is_verified=False))
        with pytest.raises(Exception, match="UNIQUE"):
            db.session.commit()
        db.session.rollback()
        db.session.remove()
