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


def test_guest_cannot_tell_who_needs_the_item(mask_ctx):
    """İhtiyaç ilanı sahibinin engelli olduğunu gösterir; giriş yapmayan kişi kim olduğunu anlayamamalı."""
    listing = db.session.get(Listing, mask_ctx["listing_id"])
    listing.title = "Ahmet için ses kayıt cihazı"
    listing.image_url = "uploads/listings/ozel.png"
    db.session.commit()
    guest = mask_ctx["app"].test_client()
    response = guest.get("/api/listings")
    item = response.get_json()[0]
    assert item == {
        "id": listing.id, "title": "Ses kayıt cihazı", "category": "Eğitim", "status": "open",
        "approval_status": "approved", "listing_type": "need", "city": "İstanbul",
        "device": "voice_recorder", "device_label": "ses kayıt cihazı",
    }
    text = response.get_data(as_text=True)
    assert not any(secret in text for secret in ("Ahmet", "Kadıköy", "Ders için", "ozel.png", "0532", "Moda"))

    # Giriş yapan üye ilanın tamamını görür
    member = mask_ctx["app"].test_client()
    _login(member, "can.mask@example.com")
    seen = _find(member, listing.id)
    assert seen["description"] == "Ders için" and seen["district"] == "Kadıköy" and seen["creator_name"] == "Ahmet Y."


def test_guest_does_not_see_who_receives_a_donation(mask_ctx):
    owner = User.query.filter_by(role="disabled").one()
    donor = User.query.filter_by(name="Zeynep Kaya").one()
    donation = Listing(
        title="Konuşan saat", description="Az kullanıldı", category="Teknoloji", listing_type="donation",
        approval_status="approved", status="matched", created_by=donor.id, matched_donor_id=owner.id,
    )
    db.session.add(donation)
    db.session.commit()
    item = _find(mask_ctx["app"].test_client(), donation.id)
    assert item["description"] == "Az kullanıldı" and item["creator_name"] == "Zeynep K."
    assert not {"matched_donor_name", "matched_donor_id", "created_by", "claimer_name"} & item.keys()


def test_member_sees_masked_name_without_contact_and_health_data(mask_ctx):
    client = mask_ctx["app"].test_client()
    _login(client, "can.mask@example.com")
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


def test_matched_donor_and_stranger_never_see_contact(mask_ctx):
    app = mask_ctx["app"]
    lid = mask_ctx["listing_id"]

    donor = app.test_client()
    csrf = _login(donor, "zeynep.mask@example.com")
    r = donor.post(f"/api/listings/{lid}/match", json={}, headers={"X-CSRF-Token": csrf})
    assert r.status_code == 200
    # Paket kargoyla gider; bağışçı üstlendikten sonra da adı ve iletişim bilgisini görmez
    for data in (r.get_json()["listing"], _find(donor, lid)):
        assert data["creator_name"] == "Ahmet Y."
        assert data.get("contact_phone") is None
        assert data["creator_percentage"] is None

    stranger = app.test_client()
    s_csrf = _login(stranger, "can.mask@example.com")
    s_item = _find(stranger, lid)
    assert s_item["creator_name"] == "Ahmet Y."
    assert s_item["matched_donor_name"] == "Zeynep K."
    assert s_item.get("contact_phone") is None

    for client, token in ((stranger, s_csrf), (donor, csrf)):
        assert client.post(f"/api/listings/{lid}/close", json={}, headers={"X-CSRF-Token": token}).status_code == 403
    owner = app.test_client()
    o_csrf = _login(owner, "ahmet.mask@example.com")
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
