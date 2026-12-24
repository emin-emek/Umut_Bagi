"""Görsel temizleme, tek kimlik, eşleşme sınırı ve iptal edilebilen oturum testleri."""
import io
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from PIL import Image

from app import create_app, db
from app.models import Listing, UploadedDocument, User, UserSession, VerificationApplication
from app.models.report import AuditLog, utc_now
from app.services.identity import hash_tc
from app.services.shipping import mark_picked_up
from app.services.report_service import purge_expired_reports
from tests.synthetic_docs import generate_valid_tc

PASSWORD = "DogruParola123!"
TC = generate_valid_tc("123456789")
OTHER_TC = generate_valid_tc("987654321")
CLAIM = {"claimer_name": "A", "claimer_phone": "0532", "claimer_address": "B"}


@pytest.fixture
def env(tmp_path):
    app = create_app({
        "TESTING": True,
        "SECRET_KEY": "hardening-test-secret-key-123",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'h.db'}",
        "REPORT_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "REPORT_STORAGE_DIR": str(tmp_path / "enc"),
        "LISTING_UPLOAD_DIR": str(tmp_path / "img"),
        "CSRF_ENABLED": False,
        "ADMIN_2FA_REQUIRED": False,
        "EVREN_API_KEY": None,
    })
    with app.app_context():
        db.create_all()
        ids = {}
        for key, role in (("ayse", "disabled"), ("fatma", "disabled"), ("donor", "donor"), ("donor2", "donor"),
                          ("admin", "admin")):
            user = User(name=key, email=f"{key}@example.com", role=role, is_verified=role == "admin")
            user.set_password(PASSWORD)
            db.session.add(user)
            db.session.commit()
            ids[key] = user.id

        def login(key):
            client = app.test_client()
            resp = client.post("/api/auth/login", json={"email": f"{key}@example.com", "password": PASSWORD})
            assert resp.status_code == 200
            return client

        yield {"app": app, "ids": ids, "login": login, "img": tmp_path / "img"}
        db.session.remove()
        db.engine.dispose()


def _get(model, ident):
    db.session.expire_all()
    return db.session.get(model, ident)


def _listing(env, owner, listing_type, **kwargs):
    listing = Listing(title="t", description="d", category="c", listing_type=listing_type,
                      approval_status="approved", created_by=env["ids"][owner], **kwargs)
    db.session.add(listing)
    db.session.commit()
    return listing.id


# --- İlan görselleri ---


def _phone_photo(image_format, size=(60, 30)):
    exif = Image.Exif()
    exif[0x0112] = 6  # telefon yan tutulmuş
    exif[0x010F] = "GizliMarka"
    exif.get_ifd(0x8825).update({1: "N", 2: (41.0, 1.0, 2.0), 3: "E", 4: (28.0, 58.0, 3.0)})
    output = io.BytesIO()
    Image.new("RGB", size, (200, 30, 30)).save(output, image_format, exif=exif)
    return output.getvalue()


@pytest.mark.parametrize("ext,image_format", [("jpg", "JPEG"), ("png", "PNG"), ("webp", "WEBP")])
def test_listing_photo_loses_location_name_and_trailing_data(env, ext, image_format):
    raw = _phone_photo(image_format)
    assert b"GizliMarka" in raw
    resp = env["login"]("donor").post("/api/listings", data={
        "title": "t", "description": "d", "category": "c",
        "image": (io.BytesIO(raw + b"<script>GIZLI</script>"), f"ayse_demir_evi.{ext}"),
    })
    assert resp.status_code == 201
    url = resp.get_json()["listing"]["image_url"]
    assert "ayse" not in url
    saved = (env["img"] / url.rsplit("/", 1)[1]).read_bytes()
    assert b"GizliMarka" not in saved and b"GIZLI" not in saved
    with Image.open(io.BytesIO(saved)) as image:
        assert not dict(image.getexif())
        assert image.size == (30, 60)  # yön bilgisi silinmeden önce uygulanmış


def test_broken_image_is_refused_and_not_stored(env):
    resp = env["login"]("donor").post("/api/listings", data={
        "title": "t", "description": "d", "category": "c",
        "image": (io.BytesIO(b"\xff\xd8\xff" + b"0" * 100), "a.jpg"),
    })
    assert resp.status_code == 400
    assert Listing.query.count() == 0
    assert not env["img"].exists()


def test_command_cleans_images_saved_by_the_old_version(env):
    env["img"].mkdir()
    (env["img"] / "abc_ayse_demir.jpg").write_bytes(_phone_photo("JPEG"))
    (env["img"] / "bozuk.jpg").write_bytes(b"\xff\xd8\xff")
    good = _listing(env, "donor", "donation", image_url="uploads/listings/abc_ayse_demir.jpg")
    bad = _listing(env, "donor", "donation", image_url="uploads/listings/bozuk.jpg")
    seed = _listing(env, "donor", "donation", image_url="uploads/clock.png")

    result = env["app"].test_cli_runner().invoke(args=["clean-listing-images"])
    assert result.exit_code == 0, result.output
    files = list(env["img"].iterdir())
    assert [f"uploads/listings/{f.name}" for f in files] == [_get(Listing, good).image_url]
    assert "ayse" not in files[0].name and b"GizliMarka" not in files[0].read_bytes()
    assert _get(Listing, bad).image_url is None
    assert _get(Listing, seed).image_url == "uploads/clock.png"


# --- Tek kimlik, tek onaylı hesap ---


def _apply(env, who, tc_no=TC, barcode="SB01-AB12-CD34"):
    payload = {"notice_read": True, "consent_accepted": True}
    if barcode:
        payload.update(barcode=barcode, tc_no=tc_no)
    resp = env["login"](who).post("/api/documents/applications", json=payload)
    assert resp.status_code == 201
    return resp.get_json()["application"]["id"]


def _review(env, app_id, result="verified", **extra):
    return env["login"]("admin").post(f"/api/admin/document-applications/{app_id}/review",
                                      json={"result": result, "verification_method": "m", **extra})


def _upload_application(env, who):
    app_id = _apply(env, who, barcode=None)
    db.session.add(UploadedDocument(
        application_id=app_id, user_id=env["ids"][who], slot="disability_report", file_sha256="r" * 64,
        mime_type="image/png", file_size_bytes=1, predicted_class="DISABILITY_REPORT",
    ))
    db.session.commit()
    return app_id


def test_same_identity_cannot_verify_a_second_account(env):
    assert _review(env, _apply(env, "ayse")).status_code == 200
    ayse = _get(User, env["ids"]["ayse"])
    assert ayse.tc_hash == hash_tc(TC) and TC not in ayse.tc_hash

    # Başvuru sahibine başka hesabın varlığı söylenmez; yönetici hesabı görür
    second = _apply(env, "fatma")
    blocked = _review(env, second)
    assert blocked.status_code == 409
    assert str(env["ids"]["ayse"]) in blocked.get_json()["error"]
    assert _get(User, env["ids"]["fatma"]).is_verified is False
    application = _get(VerificationApplication, second)
    assert application.official_verification_status == "pending_manual_review"
    assert application.report_reference_encrypted is not None
    log = AuditLog.query.filter_by(action="duplicate_identity_blocked").one()
    assert TC not in log.details

    # Yükleme yolu da aynı denetimden geçer
    upload = _upload_application(env, "fatma")
    assert _review(env, upload).status_code == 400
    assert _review(env, upload, tc_no="12345678901").status_code == 400
    assert _review(env, upload, tc_no=TC).status_code == 409
    assert _review(env, upload, tc_no=OTHER_TC).status_code == 200


def test_identity_can_be_renewed_and_is_released_with_the_account(env):
    assert _review(env, _apply(env, "ayse")).status_code == 200
    assert _review(env, _apply(env, "ayse")).status_code == 200
    env["login"]("admin").delete(f"/api/listings/admin/users/{env['ids']['ayse']}")
    assert _review(env, _apply(env, "fatma")).status_code == 200


def test_application_cannot_be_verified_after_its_evidence_is_deleted(env):
    app_id = _apply(env, "ayse")
    purge_expired_reports(now=utc_now() + timedelta(days=31))
    assert _review(env, app_id).status_code == 409
    assert _get(User, env["ids"]["ayse"]).is_verified is False
    assert _review(env, app_id, "insufficient_document").status_code == 200


def test_admin_dialog_asks_for_the_identity_number(env):
    html = env["login"]("admin").get("/admin").get_data(as_text=True)
    assert 'id="verify-tc"' in html and "tc_no:" in html


# --- Eşleşme sınırları ---


def test_donor_cannot_lock_every_need(env):
    needs = [_listing(env, "ayse", "need", contact_phone="1", contact_address="x") for _ in range(5)]
    donor = env["login"]("donor")
    codes = [donor.post(f"/api/listings/{i}/match", json={}).status_code for i in needs]
    assert codes == [200, 200, 200, 409, 409]
    # Kargoya verilen paket sınırdan düşer, başka bağışçı etkilenmez
    _get(Listing, needs[0]).cargo_code_at = utc_now()
    db.session.commit()
    assert donor.post(f"/api/listings/{needs[3]}/match", json={}).status_code == 200
    assert env["login"]("donor2").post(f"/api/listings/{needs[4]}/match", json={}).status_code == 200


def test_recipient_cannot_claim_every_donation(env):
    _get(User, env["ids"]["ayse"]).is_verified = True
    db.session.commit()
    donations = [_listing(env, "donor", "donation") for _ in range(4)]
    ayse = env["login"]("ayse")
    codes = [ayse.post(f"/api/listings/{i}/match", json=CLAIM).status_code for i in donations]
    assert codes == [200, 200, 200, 409]
    assert ayse.post(f"/api/listings/{donations[0]}/close").status_code == 200
    assert ayse.post(f"/api/listings/{donations[3]}/match", json=CLAIM).status_code == 200


def test_idle_claim_expires_but_shipped_package_stays(env):
    env["app"].config["DEMO_SHOP_ENABLED"] = True
    idle, shipped = (_listing(env, "ayse", "need", contact_phone="1", contact_address="x") for _ in range(2))
    donor = env["login"]("donor")
    for listing_id in (idle, shipped):
        assert donor.post(f"/api/listings/{listing_id}/match", json={}).status_code == 200
    mark_picked_up(_get(Listing, shipped).shipment)
    db.session.commit()

    purge_expired_reports(now=utc_now() + timedelta(hours=71))
    assert _get(Listing, idle).status == "matched"
    purge_expired_reports(now=utc_now() + timedelta(hours=73))
    listing = _get(Listing, idle)
    assert (listing.status, listing.matched_donor_id, listing.shipment) == ("open", None, None)
    assert _get(Listing, shipped).status == "matched"
    assert AuditLog.query.filter_by(action="match_offer_expired", listing_id=idle).count() == 1


# --- Oturum iptali ---


def _copy(env, client):
    copy = env["app"].test_client()
    copy.set_cookie("session", client.get_cookie("session").value)
    return copy


def test_copied_cookie_dies_with_logout_but_other_devices_stay(env):
    phone, laptop = env["login"]("donor"), env["login"]("donor")
    stolen = _copy(env, phone)
    assert stolen.get("/api/auth/me").status_code == 200
    stolen = _copy(env, phone)
    assert phone.post("/api/auth/logout").status_code == 200
    assert stolen.get("/api/auth/me").status_code == 401
    assert laptop.get("/api/auth/me").status_code == 200


def test_late_request_of_the_old_session_does_not_log_out_the_new_one(env):
    client = env["login"]("donor")
    late = _copy(env, client)
    login = client.post("/api/auth/login", json={"email": "ayse@example.com", "password": PASSWORD})
    assert login.status_code == 200
    response = late.get("/api/listings")
    # Eski oturum tanınmaz, ama cevabı tarayıcıdaki yeni çerezi de ezmez
    assert response.status_code == 200 and "Set-Cookie" not in response.headers
    assert late.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me").status_code == 200


def test_cookie_without_server_session_is_refused(env):
    client = env["app"].test_client()
    with client.session_transaction() as sess:
        sess["user_id"] = env["ids"]["admin"]
    assert client.get("/api/auth/me").status_code == 401
    # Başka kullanıcının oturumuyla kimlik değiştirilemez
    client = env["login"]("donor")
    with client.session_transaction() as sess:
        sess["user_id"] = env["ids"]["admin"]
    assert client.get("/api/auth/me").status_code == 401


def test_login_again_revokes_the_previous_session(env):
    client = env["login"]("donor")
    old = _copy(env, client)
    client.post("/api/auth/login", json={"email": "donor@example.com", "password": PASSWORD})
    assert old.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me").status_code == 200


@pytest.mark.parametrize("who,field,age,status", [
    ("admin", "last_seen_at", timedelta(minutes=29), 200),
    ("admin", "last_seen_at", timedelta(minutes=31), 401),
    ("admin", "created_at", timedelta(hours=9), 401),
    ("donor", "last_seen_at", timedelta(days=2), 200),
    ("donor", "created_at", timedelta(days=15), 401),
])
def test_session_time_limits(env, who, field, age, status):
    client = env["login"](who)
    UserSession.query.update({field: utc_now() - age})
    db.session.commit()
    assert client.get("/api/auth/me").status_code == status


def test_sessions_are_removed_with_the_user_and_when_expired(env):
    donor = env["login"]("donor")
    env["login"]("admin").delete(f"/api/listings/admin/users/{env['ids']['donor']}")
    assert donor.get("/api/auth/me").status_code == 401
    assert UserSession.query.filter_by(user_id=env["ids"]["donor"]).count() == 0
    env["login"]("ayse")
    purge_expired_reports(now=utc_now() + timedelta(days=15))
    assert UserSession.query.count() == 0


def test_raw_token_is_not_stored(env):
    client = env["login"]("donor")
    with client.session_transaction() as sess:
        assert UserSession.query.filter_by(token_hash=sess["sid"]).count() == 0


@pytest.mark.parametrize("prefix", ["postgres://", "postgresql://"])
def test_database_url_names_the_installed_driver(monkeypatch, prefix):
    pytest.importorskip("psycopg2")
    monkeypatch.setenv("DATABASE_URL", prefix + "u:p@localhost/db")
    app = create_app({"TESTING": True, "SECRET_KEY": "x" * 32})
    assert app.config["SQLALCHEMY_DATABASE_URI"] == "postgresql+psycopg2://u:p@localhost/db"
