import json
import urllib.error
from unittest.mock import patch

import pytest
from cryptography.fernet import Fernet

from app import create_app, db
from app.models.listing import Listing
from app.models.user import User


@pytest.fixture
def voice_app_ctx(tmp_path):
    db_file = tmp_path / "test_voice.db"
    fernet_key = Fernet.generate_key().decode("utf-8")

    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret-key-voice",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "REPORT_ENCRYPTION_KEY": fernet_key,
            "ENABLE_DEMO_LOGIN": False,
            "CSRF_ENABLED": True,
            "GEMINI_API_KEY": None,
        }
    )

    with app.app_context():
        db.create_all()
        disabled_user = User(
            name="Ayşe Demir",
            email="ayse.voice@example.com",
            role="disabled",
            is_verified=False,
        )
        donor_user = User(
            name="Mehmet Kaya",
            email="mehmet.voice@example.com",
            role="donor",
            is_verified=False,
        )
        admin_user = User(
            name="Vakıf Yöneticisi",
            email="admin.voice@example.com",
            role="admin",
            is_verified=True,
        )
        db.session.add_all([disabled_user, donor_user, admin_user])
        db.session.commit()

        yield {
            "app": app,
            "disabled_id": disabled_user.id,
            "donor_id": donor_user.id,
            "admin_id": admin_user.id,
        }

        db.session.remove()
        db.drop_all()


@pytest.fixture
def voice_client(voice_app_ctx):
    return voice_app_ctx["app"].test_client()


def _get_csrf(client):
    resp = client.get("/api/auth/csrf-token")
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def _login_as(client, email):
    token = _get_csrf(client)
    resp = client.post(
        "/api/auth/login",
        json={"email": email},
        headers={"X-CSRF-Token": token},
    )
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def test_voice_parse_requires_auth_and_csrf(voice_client):
    token = _get_csrf(voice_client)
    unauth = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "Tekerlekli sandalye lazım"},
        headers={"X-CSRF-Token": token},
    )
    assert unauth.status_code == 401

    _login_as(voice_client, "ayse.voice@example.com")
    no_csrf = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "Tekerlekli sandalye lazım"},
    )
    assert no_csrf.status_code == 403


def test_voice_parse_enforces_role_boundaries(voice_client):
    csrf_disabled = _login_as(voice_client, "ayse.voice@example.com")
    wrong_type_for_disabled = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "Sandalye bağışlamak istiyorum", "listing_type": "donation"},
        headers={"X-CSRF-Token": csrf_disabled},
    )
    assert wrong_type_for_disabled.status_code == 403

    csrf_donor = _login_as(voice_client, "mehmet.voice@example.com")
    wrong_type_for_donor = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "Sandalyeye ihtiyacım var", "listing_type": "need"},
        headers={"X-CSRF-Token": csrf_donor},
    )
    assert wrong_type_for_donor.status_code == 403

    csrf_admin = _login_as(voice_client, "admin.voice@example.com")
    admin_resp = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "Test"},
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert admin_resp.status_code == 403


def test_voice_need_wheelchair_complete_fallback(voice_client):
    csrf = _login_as(voice_client, "ayse.voice@example.com")
    resp = voice_client.post(
        "/api/voice/parse",
        json={
            "transcript": (
                "Merhaba, ben Antalya Muratpaşa'dan arıyorum. Babam için manuel bir "
                "tekerlekli sandalyeye ihtiyacımız var, kendisi yaklaşık 85 kilo. "
                "Mümkünse katlanabilir olursa arabaya koymamız kolay olur, acil lazım."
            ),
            "listing_type": "need",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["engine"] == "fallback"
    assert data["listing_type"] == "need"
    assert data["is_complete"] is True
    assert data["needs_follow_up"] is False
    assert data["draft"]["category"] == "Medikal"
    assert data["draft"]["city"] == "Antalya"
    assert data["draft"]["district"] == "Muratpaşa"
    assert data["draft"]["specs"]["kilo_kg"] == 85
    assert data["draft"]["urgency_score"] >= 8
    assert "Antalya" in data["confirmation_speech"]


def test_voice_need_battery_multiturn_followup(voice_client):
    csrf = _login_as(voice_client, "ayse.voice@example.com")

    turn1 = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "İşitme cihazı piline ihtiyacım var.", "listing_type": "need"},
        headers={"X-CSRF-Token": csrf},
    )
    assert turn1.status_code == 200
    d1 = turn1.get_json()
    assert d1["needs_follow_up"] is True
    assert "pil_numarasi" in d1["missing_fields"]
    assert "kaç numara" in d1["follow_up_question"].lower()

    turn2 = voice_client.post(
        "/api/voice/parse",
        json={
            "transcript": "13 numara, İzmir Bornova'dayım.",
            "listing_type": "need",
            "current_draft": d1["draft"],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert turn2.status_code == 200
    d2 = turn2.get_json()
    assert d2["is_complete"] is True
    assert d2["needs_follow_up"] is False
    assert d2["draft"]["specs"]["pil_numarasi"] == "13"
    assert d2["draft"]["city"] == "İzmir"
    assert d2["draft"]["district"] == "Bornova"


def test_voice_donor_flow_and_followup(voice_client):
    csrf = _login_as(voice_client, "mehmet.voice@example.com")

    incomplete = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "Bir tekerlekli sandalye bağışlamak istiyorum.", "listing_type": "donation"},
        headers={"X-CSRF-Token": csrf},
    )
    assert incomplete.status_code == 200
    inc_data = incomplete.get_json()
    assert inc_data["needs_follow_up"] is True
    assert "cihaz_durumu" in inc_data["missing_fields"]

    completed = voice_client.post(
        "/api/voice/parse",
        json={
            "transcript": "Az kullanılmış çok temiz, Ankara Çankaya.",
            "listing_type": "donation",
            "current_draft": inc_data["draft"],
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert completed.status_code == 200
    comp_data = completed.get_json()
    assert comp_data["is_complete"] is True
    assert comp_data["draft"]["city"] == "Ankara"
    assert comp_data["draft"]["district"] == "Çankaya"
    assert comp_data["draft"]["category"] == "Medikal"
    assert comp_data["draft"]["condition"] is not None


def test_voice_redacts_kvkk_pii(voice_client):
    csrf = _login_as(voice_client, "ayse.voice@example.com")
    resp = voice_client.post(
        "/api/voice/parse",
        json={
            "transcript": "İstanbul Kadıköy, telefonum 0532 123 45 67, T.C. 12345678901, beyaz baston lazım.",
            "listing_type": "need",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert resp.status_code == 200
    data = resp.get_json()
    assert data["pii_redacted"] is True
    assert "0532 123 45 67" not in data["draft"]["description"]
    assert "12345678901" not in data["draft"]["description"]


def test_voice_gemini_structured_output_and_error_fallback(voice_app_ctx, voice_client):
    voice_app_ctx["app"].config["GEMINI_API_KEY"] = "test-gemini-key"
    csrf = _login_as(voice_client, "mehmet.voice@example.com")

    fake_gemini_payload = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {
                            "text": json.dumps(
                                {
                                    "title": "Ankara Çankaya'da Az Kullanılmış Tekerlekli Sandalye Bağışı",
                                    "category": "Medikal",
                                    "device_name": "Tekerlekli Sandalye",
                                    "sub_type": "Manuel Katlanabilir",
                                    "city": "Ankara",
                                    "district": "Çankaya",
                                    "condition": "Az kullanılmış",
                                    "weight_kg": None,
                                    "battery_number": None,
                                    "physical_notes": None,
                                    "urgency_score": 5,
                                    "description": "Az kullanılmış katlanabilir manuel tekerlekli sandalye bağışı.",
                                    "missing_fields": [],
                                    "follow_up_question": None,
                                    "confirmation_speech": "Ankara Çankaya bölgesi için bağış ilanınız hazırlandı. Onaylıyor musunuz?",
                                }
                            )
                        }
                    ]
                }
            }
        ]
    }

    class _FakeResp:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def read(self):
            return json.dumps(fake_gemini_payload).encode("utf-8")

    with patch("urllib.request.urlopen", return_value=_FakeResp()) as mock_open:
        ok_resp = voice_client.post(
            "/api/voice/parse",
            json={"transcript": "Ankara Çankaya'da az kullanılmış sandalye bağışlıyorum."},
            headers={"X-CSRF-Token": csrf},
        )
        assert ok_resp.status_code == 200
        ok_data = ok_resp.get_json()
        assert ok_data["engine"] == "gemini"
        assert ok_data["fallback_on_error"] is False
        req_arg = mock_open.call_args[0][0]
        assert req_arg.headers.get("X-goog-api-key") == "test-gemini-key"
        assert "test-gemini-key" not in req_arg.full_url

    with patch("urllib.request.urlopen", side_effect=urllib.error.URLError("timeout")):
        fb_resp = voice_client.post(
            "/api/voice/parse",
            json={"transcript": "Ankara Çankaya'da az kullanılmış tekerlekli sandalye bağışlıyorum."},
            headers={"X-CSRF-Token": csrf},
        )
        assert fb_resp.status_code == 200
        fb_data = fb_resp.get_json()
        assert fb_data["engine"] == "fallback"
        assert fb_data["fallback_on_error"] is True


def test_voice_draft_publishes_to_listings_for_both_roles(voice_app_ctx, voice_client):
    csrf_disabled = _login_as(voice_client, "ayse.voice@example.com")
    parse_need = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "Antalya Muratpaşa'dan arıyorum, manuel tekerlekli sandalye lazım, 85 kilo acil."},
        headers={"X-CSRF-Token": csrf_disabled},
    ).get_json()

    create_need = voice_client.post(
        "/api/listings",
        data={
            "title": parse_need["draft"]["title"],
            "category": parse_need["draft"]["category"],
            "description": parse_need["draft"]["description"],
            "listing_type": "need",
            "city": parse_need["draft"]["city"],
            "district": parse_need["draft"]["district"],
            "contact_phone": "05551112233",
            "contact_address": "Muratpaşa Mah. No:10",
        },
        headers={"X-CSRF-Token": csrf_disabled},
    )
    assert create_need.status_code == 201
    assert create_need.get_json()["listing"]["approval_status"] == "pending_verification"

    csrf_donor = _login_as(voice_client, "mehmet.voice@example.com")
    parse_donation = voice_client.post(
        "/api/voice/parse",
        json={"transcript": "Ankara Çankaya'dayım, sıfır durumda Braille kitap seti bağışlamak istiyorum."},
        headers={"X-CSRF-Token": csrf_donor},
    ).get_json()

    create_donation = voice_client.post(
        "/api/listings",
        data={
            "title": parse_donation["draft"]["title"],
            "category": parse_donation["draft"]["category"],
            "description": parse_donation["draft"]["description"],
            "listing_type": "donation",
            "city": parse_donation["draft"]["city"],
            "district": parse_donation["draft"]["district"],
        },
        headers={"X-CSRF-Token": csrf_donor},
    )
    assert create_donation.status_code == 201
    assert create_donation.get_json()["listing"]["approval_status"] == "approved"

    with voice_app_ctx["app"].app_context():
        assert Listing.query.count() == 2
