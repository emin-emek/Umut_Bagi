import pytest
from cryptography.fernet import Fernet

from app import create_app, db
from app.models.listing import Listing
from app.models.user import User
from app.services.masking import mask_name, mask_phone
from app.services.voice_assistant import redact_pii


@pytest.fixture
def mask_ctx(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-secret-key-masking",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'mask.db'}",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "REPORT_ENCRYPTION_KEY": Fernet.generate_key().decode("utf-8"),
            "CSRF_ENABLED": True,
            "EVREN_API_KEY": None,
        }
    )
    with app.app_context():
        db.create_all()
        owner = User(name="Ahmet Yılmaz", email="ahmet.mask@example.com", role="disabled",
                     is_verified=True, disability_percentage=70, disability_group="Görme Engeli")
        owner.set_password("MaskTest123!")
        donor = User(name="Zeynep Kaya", email="zeynep.mask@example.com", role="donor")
        donor.set_password("MaskTest123!")
        stranger = User(name="Can Demir", email="can.mask@example.com", role="donor")
        stranger.set_password("MaskTest123!")
        db.session.add_all([owner, donor, stranger])
        db.session.commit()
        listing = Listing(
            title="Ses Kayıt Cihazı", description="Ders için", category="Eğitim",
            listing_type="need", approval_status="approved", status="open",
            city="İstanbul", district="Kadıköy", contact_phone="05321112233",
            contact_address="Moda Mah. Gizli Sok. No:9", created_by=owner.id,
        )
        db.session.add(listing)
        db.session.commit()
        yield {"app": app, "listing_id": listing.id}
        db.session.remove()
        db.drop_all()


def _login(client, email):
    token = client.get("/api/auth/csrf-token").get_json()["csrf_token"]
    resp = client.post("/api/auth/login", json={"email": email, "password": "MaskTest123!"},
                       headers={"X-CSRF-Token": token})
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def _find(client, listing_id):
    return next(x for x in client.get("/api/listings").get_json() if x["id"] == listing_id)


def test_mask_helpers():
    assert mask_name("Ahmet Yılmaz") == "Ahmet Y."
    assert mask_name("Mehmet Emin Emek") == "Mehmet E. E."
    assert mask_phone("0537 834 67 12") == "0537 *** ** 12"


def test_public_listing_masks_name_contact_and_health_data(mask_ctx):
    client = mask_ctx["app"].test_client()
    item = _find(client, mask_ctx["listing_id"])
    assert item["creator_name"] == "Ahmet Y."
    assert item["creator_percentage"] is None
    assert item["creator_group"] is None
    assert item.get("contact_phone") is None
    assert item.get("contact_address") is None
    assert item["creator_is_verified"] is True


def test_owner_sees_own_full_data(mask_ctx):
    client = mask_ctx["app"].test_client()
    _login(client, "ahmet.mask@example.com")
    item = _find(client, mask_ctx["listing_id"])
    assert item["creator_name"] == "Ahmet Yılmaz"
    assert item["creator_percentage"] == 70
    assert item["contact_phone"] == "05321112233"


def test_neither_matched_donor_nor_stranger_sees_contact_and_close_flow(mask_ctx):
    app = mask_ctx["app"]
    lid = mask_ctx["listing_id"]

    donor = app.test_client()
    csrf = _login(donor, "zeynep.mask@example.com")
    r = donor.post(f"/api/listings/{lid}/match", json={}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    # İhtiyaç sahibi kabul edene kadar ad ve iletişim bilgisi kapalıdır
    pending = r.get_json()["listing"]
    assert pending["creator_name"] == "Ahmet Y."
    assert "contact_phone" not in pending

    owner = app.test_client()
    o_csrf = _login(owner, "ahmet.mask@example.com")
    accepted = owner.post(f"/api/listings/{lid}/accept-match", json={"donor_id": pending["matched_donor_id"]},
                          headers={"X-CSRF-Token": o_csrf})
    assert accepted.status_code == 200

    data = _find(donor, lid)
    assert data["creator_name"] == "Ahmet Y."
    assert "contact_phone" not in data and "contact_address" not in data
    assert data["creator_percentage"] is None  # Sağlık verisi bağışçıya da açılmaz

    stranger = app.test_client()
    s_csrf = _login(stranger, "can.mask@example.com")
    s_item = _find(stranger, lid)
    assert s_item["creator_name"] == "Ahmet Y."
    assert s_item["matched_donor_name"] == "Zeynep K."
    assert s_item.get("contact_phone") is None

    assert stranger.post(f"/api/listings/{lid}/close", json={},
                         headers={"X-CSRF-Token": s_csrf}).status_code == 403

    assert donor.post(f"/api/listings/{lid}/close", json={}, headers={"X-CSRF-Token": csrf}).status_code == 403
    closed = owner.post(f"/api/listings/{lid}/close", json={}, headers={"X-CSRF-Token": o_csrf})
    assert closed.status_code == 200
    assert closed.get_json()["listing"]["status"] == "closed"


def test_owner_cannot_match_own_listing(mask_ctx):
    client = mask_ctx["app"].test_client()
    csrf = _login(client, "ahmet.mask@example.com")
    r = client.post(f"/api/listings/{mask_ctx['listing_id']}/match", json={},
                    headers={"X-CSRF-Token": csrf})
    assert r.status_code in (400, 403)


def test_voice_redaction_covers_email_spoken_phone_and_street_address():
    text = (
        "Kadıköy'deyim, mailim ayse.demir@gmail.com, telefonum sıfır beş yüz otuz iki "
        "yüz yirmi üç kırk beş altmış yedi, adresim Caferağa Mahallesi Moda Caddesi No 12."
    )
    cleaned, redacted = redact_pii(text)
    assert redacted is True
    assert "ayse.demir@gmail.com" not in cleaned
    assert "otuz iki" not in cleaned
    assert "Moda Caddesi" not in cleaned
    assert "Kadıköy" in cleaned
