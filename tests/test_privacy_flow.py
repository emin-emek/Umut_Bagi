"""Barkodlu rapor onayı, ayrı rıza kayıtları, bağışçı kabulü ve iki adımlı yönetici girişi testleri."""
import sqlite3
import time
from datetime import date, datetime, timedelta
from pathlib import Path

import pyotp
import pytest
from cryptography.fernet import Fernet

from app import create_app, db, ensure_schema_columns, two_factor
from app.models import HealthReport, Listing, UploadedDocument, User, VerificationApplication
from app.models.report import AuditLog, ConsentRecord, turkey_date, utc_now
from app.privacy import ACCOUNT_CONSENT_VERSION, NOTICE_VERSION, REPORT_CONSENT_VERSION
from app.security import create_user_session
from app.services.report_service import purge_expired_reports
from tests.synthetic_docs import generate_valid_tc

ROOT = Path(__file__).resolve().parent.parent
PASSWORD = "DogruParola123!"
TC = generate_valid_tc("123456789")
BARCODE = "SB01-AB12-CD34"


@pytest.fixture
def env(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "privacy-test-secret-key-12345",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'p.db'}",
            "REPORT_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "REPORT_STORAGE_DIR": str(tmp_path / "enc"),
            "REPORT_RETENTION_DAYS": 30,
            "CSRF_ENABLED": False,
            "ADMIN_2FA_REQUIRED": True,
            "EVREN_API_KEY": None,
        }
    )
    with app.app_context():
        db.create_all()
        users = {}
        for key, role in (("disabled", "disabled"), ("donor", "donor"), ("donor2", "donor"), ("admin", "admin")):
            user = User(name=f"{key.title()} Kisi", email=f"{key}@example.com", role=role, is_verified=role == "admin")
            user.set_password(PASSWORD)
            db.session.add(user)
            users[key] = user
        db.session.commit()
        ids = {key: user.id for key, user in users.items()}

        def client(key=None):
            c = app.test_client()
            if key:
                token = create_user_session(ids[key])
                with c.session_transaction() as sess:
                    sess["sid"] = token
                    sess["user_id"] = ids[key]
                    sess["csrf_token"] = "t"
            return c

        yield {"app": app, "ids": ids, "client": client}
        db.session.remove()
        db.engine.dispose()


def _apply(env, **overrides):
    payload = {"notice_read": True, "consent_accepted": True, "barcode": BARCODE, "tc_no": TC, **overrides}
    return env["client"]("disabled").post("/api/documents/applications", json=payload)


def _review(env, app_id, result="verified", **extra):
    return env["client"]("admin").post(
        f"/api/admin/document-applications/{app_id}/review",
        json={"result": result, "verification_method": "e-Devlet barkod sorgusu", **extra},
    )


def _user(env, key="disabled"):
    db.session.expire_all()
    return db.session.get(User, env["ids"][key])


def _need(env, **kwargs):
    values = dict(
        title="Baston", description="d", category="Medikal", listing_type="need", approval_status="approved",
        contact_phone="05321112233", contact_address="Gizli Sokak 1", created_by=env["ids"]["disabled"],
    )
    values.update(kwargs)
    listing = Listing(**values)
    db.session.add(listing)
    db.session.commit()
    return listing


# --- Barkodlu rapor onayı ---


def test_admin_times_are_marked_as_utc(env):
    """Ek olmadan gönderilen UTC saati tarayıcı yerel sanıyor ve panel 3 saat geri gösteriyordu."""
    app_id = _apply(env).get_json()["application"]["id"]
    admin = env["client"]("admin")
    application = db.session.get(VerificationApplication, app_id)
    queued = admin.get("/api/admin/document-applications").get_json()["applications"][0]
    assert queued["verification_submitted_at"] == application.verification_submitted_at.isoformat() + "Z"
    assert queued["verification_reviewed_at"] is None

    logs = admin.get("/api/admin/audit-logs").get_json()["logs"]
    assert logs and all(entry["created_at"].endswith("Z") for entry in logs)

    # Geçerlilik tarihi saat içermez, olduğu gibi kalır
    until = turkey_date() + timedelta(days=30)
    assert _review(env, app_id, report_valid_until=until.isoformat()).status_code == 200
    profile = env["client"]("disabled").get("/api/auth/me").get_json()["user"]
    assert profile["report_expiry_date"] == until.isoformat()
    assert profile["verification_submitted_at"].endswith("Z")


def test_barcode_application_is_encrypted_audited_and_erased_after_decision(env):
    resp = _apply(env, barcode=" sb01-ab12 -cd34 ")
    assert resp.status_code == 201
    body = resp.get_data(as_text=True)
    assert TC not in body and BARCODE not in body

    application = db.session.get(VerificationApplication, resp.get_json()["application"]["id"])
    assert application.verification_channel == "barcode"
    assert TC not in application.report_reference_encrypted and BARCODE not in application.report_reference_encrypted

    admin = env["client"]("admin")
    assert TC not in admin.get("/api/admin/document-applications").get_data(as_text=True)
    url = f"/api/admin/document-applications/{application.id}/reference"
    assert env["client"]("disabled").post(url).status_code == 403
    shown = admin.post(url)
    assert shown.get_json() == {"barcode": BARCODE, "tc_no": TC, "account_name": "Disabled Kisi"}
    assert shown.headers["Cache-Control"] == "no-store"
    log = AuditLog.query.filter_by(action="report_reference_viewed").one()
    assert TC not in log.details and BARCODE not in log.details

    assert _review(env, application.id).status_code == 200
    assert _user(env).is_verified is True
    assert db.session.get(VerificationApplication, application.id).report_reference_encrypted is None
    assert admin.post(url).status_code == 410


@pytest.mark.parametrize(
    "overrides",
    [{"tc_no": "12345678901"}, {"tc_no": ""}, {"barcode": ""}, {"barcode": "kısa"}, {"barcode": "<script>alert</script>"},
     {"notice_read": False}, {"consent_accepted": False}],
)
def test_invalid_barcode_applications_are_refused(env, overrides):
    assert _apply(env, **overrides).status_code == 400
    assert VerificationApplication.query.count() == 0


def test_barcode_application_does_not_accept_files(env):
    app_id = _apply(env).get_json()["application"]["id"]
    resp = env["client"]("disabled").post(
        f"/api/documents/applications/{app_id}/upload", data={"slot": "disability_report"}
    )
    assert resp.status_code == 409


def test_barcode_decision_allows_listing_approval(env):
    listing = _need(env, approval_status="pending_verification")
    app_id = _apply(env, listing_id=listing.id).get_json()["application"]["id"]
    assert _review(env, app_id).status_code == 200
    db.session.expire_all()
    assert listing.approval_status == "approved"


def test_verification_ends_when_the_report_expires(env):
    app_id = _apply(env).get_json()["application"]["id"]
    yesterday = (turkey_date() - timedelta(days=1)).isoformat()
    assert _review(env, app_id, report_valid_until=yesterday).status_code == 400
    assert _review(env, app_id, report_valid_until="bozuk").status_code == 400
    assert _review(env, app_id, report_valid_until=turkey_date().isoformat()).status_code == 200
    assert _user(env).has_current_verification is True

    # Süre geçtiğinde temizlik görevi beklenmeden talep engellenir
    user = _user(env)
    user.report_expiry_date = turkey_date() - timedelta(days=1)
    donation = Listing(title="Bağış", description="d", category="c", listing_type="donation",
                       approval_status="approved", created_by=env["ids"]["donor"])
    db.session.add(donation)
    db.session.commit()
    claim = {"claimer_name": "A", "claimer_phone": "0532", "claimer_address": "B"}
    client = env["client"]("disabled")
    assert client.post(f"/api/listings/{donation.id}/match", json=claim).status_code == 403
    assert client.get("/api/auth/me").get_json()["user"]["is_verified"] is False

    purge_expired_reports()
    assert _user(env).is_verified is False
    assert _user(env).donation_eligibility_status == "not_eligible"
    verify_url = f"/api/listings/admin/users/{env['ids']['disabled']}/verify"
    assert env["client"]("admin").post(verify_url).status_code == 400


def test_report_validity_follows_the_date_in_turkey(env, monkeypatch):
    """Rapor 10 Mart'a kadar geçerliyse Türkiye'de 11 Mart 00:00'da biter; UTC'de o sırada hâlâ 10 Mart'tır."""
    user = _user(env)
    user.is_verified, user.report_expiry_date = True, date(2026, 3, 10)
    db.session.commit()
    last_minute, midnight = datetime(2026, 3, 10, 20, 59), datetime(2026, 3, 10, 21, 0)

    monkeypatch.setattr("app.models.report.utc_now", lambda: last_minute)
    assert _user(env).has_current_verification is True
    purge_expired_reports(now=last_minute)
    assert _user(env).is_verified is True

    monkeypatch.setattr("app.models.report.utc_now", lambda: midnight)
    assert _user(env).has_current_verification is False
    app_id = _apply(env).get_json()["application"]["id"]
    assert _review(env, app_id, report_valid_until="2026-03-10").status_code == 400
    purge_expired_reports(now=midnight)
    assert _user(env).is_verified is False


def test_purge_removes_undecided_references_and_legacy_identity_images(env):
    app_id = _apply(env).get_json()["application"]["id"]
    storage = Path(env["app"].config["REPORT_STORAGE_DIR"])
    storage.mkdir(exist_ok=True)
    (storage / "eski.enc").write_bytes(b"x")
    doc = UploadedDocument(
        application_id=app_id, user_id=env["ids"]["disabled"], slot="id_front", file_sha256="a" * 64,
        mime_type="image/png", file_size_bytes=1, predicted_class="TC_ID_FRONT", storage_filename="eski.enc",
        extracted_fields_encrypted="x", retention_expires_at=utc_now() + timedelta(days=5),
    )
    db.session.add(doc)
    db.session.commit()

    purge_expired_reports()
    db.session.expire_all()
    application = db.session.get(VerificationApplication, app_id)
    assert application.report_reference_encrypted is not None
    assert not (storage / "eski.enc").exists()
    assert doc.storage_filename is None and doc.extracted_fields_encrypted is None

    purge_expired_reports(now=utc_now() + timedelta(days=31))
    db.session.expire_all()
    assert application.report_reference_encrypted is None


# --- Aydınlatma ve açık rıza ---


def _register(env, **overrides):
    payload = {"name": "Yeni Kisi", "email": "yeni@example.com", "password": PASSWORD, "role": "disabled",
               "phone": "0532 111 22 33", "address": "Umut Mah. 5. Sok. No: 3, Konak/İzmir",
               "notice_read": True, "health_consent": True, **overrides}
    return env["client"]().post("/api/auth/register", json=payload)


def test_registration_records_notice_and_health_consent_separately(env):
    assert _register(env, notice_read=False).status_code == 400
    assert _register(env, health_consent=False).status_code == 400
    assert User.query.filter_by(email="yeni@example.com").first() is None

    resp = _register(env, disability_summary="Görme engelliyim")
    assert resp.status_code == 201
    user = User.query.filter_by(email="yeni@example.com").one()
    assert user.disability_summary is None  # Kayıtta sağlık ayrıntısı alınmaz
    assert {c.consent_version for c in ConsentRecord.query.filter_by(user_id=user.id)} == {
        NOTICE_VERSION, ACCOUNT_CONSENT_VERSION,
    }

    assert _register(env, email="b@example.com", phone="0532 111 22 34", role="donor", health_consent=False).status_code == 201
    donor = User.query.filter_by(email="b@example.com").one()
    assert [c.consent_version for c in ConsentRecord.query.filter_by(user_id=donor.id)] == [NOTICE_VERSION]


def test_report_application_records_its_own_consent(env):
    app_id = _apply(env).get_json()["application"]["id"]
    application = db.session.get(VerificationApplication, app_id)
    assert application.consent_record.consent_version == REPORT_CONSENT_VERSION
    assert ConsentRecord.query.filter_by(consent_version=NOTICE_VERSION).count() == 1


def test_notice_page_reflects_configuration(env):
    env["app"].config.update(DATA_CONTROLLER_NAME="Örnek Vakfı", DATA_HOSTING_NOTE="Sunucular yurt dışındadır.")
    html = env["client"]().get("/aydinlatma").get_data(as_text=True)
    for text in ("Örnek Vakfı", "Sunucular yurt dışındadır.", "30 gün", "Kimlik kartı görüntüsü istemiyoruz."):
        assert text in html
    assert "EVREN" not in html
    env["app"].config["EVREN_API_KEY"] = "k"
    assert "EVREN" in env["client"]().get("/aydinlatma").get_data(as_text=True)


def test_forms_have_no_identity_upload_and_keep_consents_apart(env):
    listings = env["client"]().get("/listings-view").get_data(as_text=True)
    assert "doc-id-front" not in listings and "doc-id-back" not in listings
    assert 'id="report-notice-checkbox"' in listings and 'id="report-consent-checkbox"' in listings
    auth = env["client"]().get("/auth/view").get_data(as_text=True)
    assert 'id="register-notice"' in auth and 'id="register-consent"' in auth
    assert "register-disability" not in auth


# --- Bağışçının kabulü ---


def _match(env, listing, donor="donor"):
    return env["client"](donor).post(f"/api/listings/{listing.id}/match", json={})


def _decline(env, listing, donor="donor", actor="disabled"):
    return env["client"](actor).post(
        f"/api/listings/{listing.id}/decline-match", json={"donor_id": env["ids"][donor]}
    )


def _view(env, listing, key):
    return next(i for i in env["client"](key).get("/api/listings").get_json() if i["id"] == listing.id)


def test_claimed_need_goes_by_cargo_and_never_opens_contact(env):
    listing = _need(env)
    assert _match(env, listing).status_code == 200
    for key in ("donor", "donor2"):
        seen = _view(env, listing, key)
        assert "contact_phone" not in seen and seen["creator_name"] == "Disabled K."
    assert _view(env, listing, "disabled")["matched_donor_name"] == "Donor K."  # Eşleşenler birbirini kısaltılmış görür
    db.session.expire_all()
    assert (listing.status, listing.delivery_method) == ("matched", "cargo")

    # Teslimi yalnızca alıcı onaylar; üstlenmek tek başına puan kazandırmaz
    assert env["client"]("donor").post(f"/api/listings/{listing.id}/close").status_code == 403
    assert _user(env, "donor").get_goodness_points() == 0
    assert env["client"]("disabled").post(f"/api/listings/{listing.id}/close").status_code == 200
    assert _user(env, "donor").get_goodness_points() == 50
    db.session.expire_all()
    assert listing.contact_phone is None and listing.contact_address is None


def test_owner_can_refuse_before_shipping_and_the_donor_cannot_return(env):
    listing = _need(env)
    assert _decline(env, listing).status_code == 400
    _match(env, listing)
    assert _decline(env, listing, actor="donor").status_code == 403
    assert _decline(env, listing, donor="donor2").status_code == 409
    assert _decline(env, listing).status_code == 200
    seen = _view(env, listing, "donor")
    assert seen["status"] == "open" and "contact_phone" not in seen
    assert _match(env, listing).status_code == 403
    assert _match(env, listing, "donor2").status_code == 200
    _set_code(env, listing)
    assert _decline(env, listing, donor="donor2").status_code == 409


def test_need_without_delivery_details_cannot_be_claimed(env):
    listing = _need(env, contact_phone=None, contact_address=None)
    assert _match(env, listing).status_code == 409
    user = _user(env)
    user.phone, user.address = "05550001122", "Profil Sokak 3"
    db.session.commit()
    assert _match(env, listing).status_code == 200
    db.session.expire_all()
    assert listing.contact_address == "Profil Sokak 3"


# --- Kargo kodlu teslimat ---

SECRETS = ("Disabled Kisi", "05321112233", "Gizli Sokak")


def _donation(env):
    listing = Listing(title="Walker", description="d", category="Medikal", listing_type="donation",
                      approval_status="approved", created_by=env["ids"]["donor"])
    db.session.add(listing)
    db.session.commit()
    return listing


def _claim(env, listing, **extra):
    payload = {"claimer_name": "Disabled Kisi", "claimer_phone": "05321112233", "claimer_address": "Gizli Sokak 1"}
    return env["client"]("disabled").post(f"/api/listings/{listing.id}/match", json={**payload, **extra})


def _set_code(env, listing, actor="admin", company="PTT Kargo", code="KP 1234-5678"):
    return env["client"](actor).post(
        f"/api/listings/admin/listings/{listing.id}/cargo", json={"company": company, "code": code}
    )


def _verified(env):
    user = _user(env)
    user.is_verified = True
    db.session.commit()


@pytest.mark.parametrize("listing_type", ["need", "donation"])
def test_cargo_delivery_never_reveals_the_recipient_to_the_donor(env, listing_type):
    _verified(env)
    donor = env["client"]("donor")
    seen_by_donor = []

    if listing_type == "need":
        listing = _need(env)
        seen_by_donor.append(_match(env, listing).get_data(as_text=True))
    else:
        listing = _donation(env)
        assert _claim(env, listing).status_code == 200
    seen_by_donor.append(donor.get("/api/listings").get_data(as_text=True))
    waiting = _view(env, listing, "donor")
    assert waiting["needs_cargo_code"] is True and waiting["cargo_code"] is None

    assert _set_code(env, listing, actor="donor").status_code == 403
    assert _set_code(env, listing).status_code == 200
    seen_by_donor.append(donor.get("/api/listings").get_data(as_text=True))
    ready = _view(env, listing, "donor")
    assert (ready["cargo_company"], ready["cargo_code"]) == ("PTT Kargo", "KP1234-5678")
    assert not any(secret in text for secret in SECRETS for text in seen_by_donor)

    # Üçüncü kişiler kodu da görmez, alıcı görür
    assert "cargo_code" not in _view(env, listing, "donor2")
    assert _view(env, listing, "disabled")["cargo_code"] == "KP1234-5678"

    # Teslimi yalnızca alıcı onaylar; sonra adres silinir
    assert donor.post(f"/api/listings/{listing.id}/close").status_code == 403
    assert env["client"]("disabled").post(f"/api/listings/{listing.id}/close").status_code == 200
    db.session.expire_all()
    assert listing.recipient_contact()["address"] is None and listing.recipient_contact()["phone"] is None
    assert not any(secret in donor.get("/api/listings").get_data(as_text=True) for secret in SECRETS)


def test_admin_opens_recipient_address_only_through_the_audited_request(env):
    listing = _need(env)
    admin = env["client"]("admin")
    url = f"/api/listings/admin/listings/{listing.id}/recipient"
    assert admin.post(url).status_code == 409  # Eşleşme yokken adrese gerek yoktur
    _match(env, listing)

    for path in ("/api/listings", "/api/listings/admin/data"):
        assert "Gizli Sokak" not in admin.get(path).get_data(as_text=True)
    assert env["client"]("donor").post(url).status_code == 403
    shown = admin.post(url)
    assert shown.get_json() == {"name": "Disabled Kisi", "phone": "05321112233", "address": "Gizli Sokak 1"}
    assert shown.headers["Cache-Control"] == "no-store"
    log = AuditLog.query.filter_by(action="recipient_address_viewed").one()
    assert "Gizli Sokak" not in log.details


def test_cargo_code_is_validated_and_not_reused(env):
    first, second = _need(env), _need(env)
    for listing in (first, second):
        _match(env, listing)
    assert _set_code(env, first, code="<b>").status_code == 400
    assert _set_code(env, first, company="").status_code == 400
    assert _set_code(env, first).status_code == 200
    assert _set_code(env, second).status_code == 409
    assert _set_code(env, first, code="KP-DUZELTME").status_code == 200


def test_report_decision_covers_all_needs_and_later_needs_are_published(env):
    user = _user(env)
    assert not user.has_current_verification
    needs = [_need(env), _need(env)]
    for need in needs:
        need.approval_status = "pending_verification"
    db.session.commit()
    created = env["client"]("disabled").post(
        "/api/documents/applications",
        json={"consent_accepted": True, "notice_read": True, "barcode": BARCODE, "tc_no": TC},
    )
    assert created.status_code == 201, created.get_json()
    app_id = created.get_json()["application"]["id"]
    decided = env["client"]("admin").post(
        f"/api/admin/document-applications/{app_id}/review",
        json={"result": "verified", "verification_method": "e-Devlet", "tc_no": TC},
    )
    assert decided.status_code == 200, decided.get_json()
    db.session.expire_all()
    assert {need.approval_status for need in needs} == {"approved"}
    # Raporu onaylı kişinin sonraki ilanı takılı kalmaz
    later = env["client"]("disabled").post("/api/listings", data={
        "title": "Baston", "description": "d", "category": "Medikal", "listing_type": "need", "city": "İzmir",
        "contact_phone": "0532 123 45 67", "contact_address": "Deneme Sokak 1"})
    assert later.status_code == 201, later.get_json()
    assert later.get_json()["listing"]["approval_status"] == "approved"


def test_cancelled_shipment_does_not_leak_its_code_to_the_next_donor(env):
    listing = _need(env)
    _match(env, listing)
    _set_code(env, listing)
    assert env["client"]("donor").post(f"/api/listings/{listing.id}/cancel").status_code == 200
    _match(env, listing, "donor2")
    seen = _view(env, listing, "donor2")
    assert seen["cargo_code"] is None
    assert "cargo_code" not in _view(env, listing, "donor")


def test_purge_erases_contacts_of_finished_and_forgotten_deliveries(env):
    closed = _need(env, status="closed")
    waiting, shipped = _need(env), _need(env)
    for listing in (waiting, shipped):
        _match(env, listing)
    _set_code(env, shipped)

    purge_expired_reports()
    db.session.expire_all()
    assert closed.contact_address is None
    assert waiting.contact_address and shipped.contact_address

    purge_expired_reports(now=utc_now() + timedelta(days=31))
    db.session.expire_all()
    assert waiting.contact_address  # Kod girilmemiş gönderi için adres hâlâ gerekli
    assert shipped.contact_address is None and shipped.cargo_code


def test_pending_offers_of_the_old_version_become_hidden_cargo_deliveries(env):
    listing = _need(env, status="matched", matched_donor_id=env["ids"]["donor"], match_requested_at=utc_now())
    ensure_schema_columns(env["app"])
    db.session.expire_all()
    assert listing.match_confirmed_at is not None
    seen = _view(env, listing, "donor")
    assert seen["needs_cargo_code"] is True and "contact_phone" not in seen


def test_schema_upgrade_keeps_existing_matches_open(tmp_path):
    db_file = tmp_path / "eski.db"
    conn = sqlite3.connect(db_file)
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    for line in ("    match_confirmed_at DATETIME,\n", "    match_requested_at DATETIME,\n", "    declined_donor_ids TEXT,\n",
                 "    device VARCHAR(40),\n", "    specs TEXT,\n",
                 "    fulfilled_by_id INTEGER REFERENCES listings (id) ON DELETE SET NULL,\n",
                 "    dismissed_donation_ids TEXT,\n", "    max_weight_kg INTEGER,\n",
                 "    offered_need_ids TEXT,\n", "    offered_at DATETIME,\n",
                 "CREATE INDEX IF NOT EXISTS ix_listings_fulfilled_by_id ON listings (fulfilled_by_id);\n",
                 "    delivery_method VARCHAR(10) DEFAULT 'cargo' NOT NULL CHECK (delivery_method IN ('cargo', 'hand')),\n",
                 "    cargo_company VARCHAR(60),\n", "    cargo_code VARCHAR(64),\n", "    cargo_code_at DATETIME,\n",
                 "    verification_channel VARCHAR(16) DEFAULT 'upload' NOT NULL,\n",
                 "    report_reference_encrypted TEXT,\n", "    totp_secret_encrypted TEXT,\n",
                 "    totp_confirmed_at DATETIME,\n", "    totp_last_step INTEGER,\n"):
        assert schema.count(line) == 1
        schema = schema.replace(line, "")
    conn.executescript(schema)
    conn.execute("INSERT INTO users (name, email, role) VALUES ('A', 'a@x.com', 'disabled')")
    for listing_type, status in (("need", "matched"), ("need", "open"), ("donation", "matched")):
        conn.execute(
            "INSERT INTO listings (title, description, category, listing_type, status, created_by) "
            "VALUES ('t', 'd', 'c', ?, ?, 1)", (listing_type, status),
        )
    conn.commit()
    conn.close()
    app = create_app({"TESTING": True, "SECRET_KEY": "x" * 32, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    ensure_schema_columns(app)
    ensure_schema_columns(app)
    with app.app_context():
        assert [bool(l.match_confirmed_at) for l in Listing.query.order_by(Listing.id)] == [True, False, False]
        assert [l.delivery_method for l in Listing.query.order_by(Listing.id)] == ["cargo", "cargo", "cargo"]
        assert VerificationApplication.query.count() == HealthReport.query.count() == 0
        assert User.query.one().totp_secret_encrypted is None
        db.session.remove()
        db.engine.dispose()


# --- İki adımlı yönetici girişi ---


def _password_step(env, key="admin"):
    client = env["client"]()
    resp = client.post("/api/auth/login", json={"email": f"{key}@example.com", "password": PASSWORD})
    return client, resp


def _code(secret, offset=0):
    return pyotp.TOTP(secret).at(int(time.time()) + offset)


def _enroll(env):
    client, _resp = _password_step(env)
    secret = client.post("/api/auth/2fa/setup").get_json()["secret"]
    assert client.post("/api/auth/2fa/verify", json={"code": _code(secret, -30)}).status_code == 200
    return client, secret


def test_admin_password_alone_does_not_open_a_session(env):
    client, resp = _password_step(env)
    assert resp.status_code == 202 and resp.get_json()["two_factor"] == "setup"
    assert "user" not in resp.get_json()
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/admin/document-applications").status_code == 401
    # Diğer roller etkilenmez
    assert _password_step(env, "donor")[1].status_code == 200


def test_admin_enrolls_then_signs_in_with_a_code(env):
    client, secret = _enroll(env)
    assert client.get("/api/admin/document-applications").status_code == 200
    assert secret not in _user(env, "admin").totp_secret_encrypted

    client, resp = _password_step(env)
    assert resp.get_json()["two_factor"] == "verify"
    # Kurulumdan sonra anahtar bir daha gösterilmez
    assert client.post("/api/auth/2fa/setup").status_code == 409
    assert client.post("/api/auth/2fa/verify", json={"code": "abc"}).status_code == 401
    code = _code(secret)
    assert client.post("/api/auth/2fa/verify", json={"code": f"{code[:3]} {code[3:]}"}).status_code == 200

    # Aynı kod ikinci kez kullanılamaz
    replay, _resp = _password_step(env)
    assert replay.post("/api/auth/2fa/verify", json={"code": code}).status_code == 401


def test_two_factor_guessing_is_limited_across_sessions(env):
    _client, secret = _enroll(env)
    wrong = "000000" if _code(secret) != "000000" else "111111"
    codes = []
    for _ in range(6):
        client, _resp = _password_step(env)
        codes.append(client.post("/api/auth/2fa/verify", json={"code": wrong}).status_code)
    assert codes == [401] * 5 + [429]
    client, _resp = _password_step(env)
    assert client.post("/api/auth/2fa/verify", json={"code": _code(secret, 30)}).status_code == 429


def test_two_factor_step_expires_and_requires_password(env):
    assert env["client"]().post("/api/auth/2fa/setup").status_code == 401
    assert env["client"]("donor").post("/api/auth/2fa/verify", json={"code": "123456"}).status_code == 401
    client, _resp = _password_step(env)
    with client.session_transaction() as sess:
        sess["pending_2fa"] = {**sess["pending_2fa"], "at": int(time.time()) - 601}
    assert client.post("/api/auth/2fa/setup").status_code == 401


def test_lost_phone_can_be_reset_from_the_command_line(env):
    _enroll(env)
    runner = env["app"].test_cli_runner()
    assert runner.invoke(args=["reset-admin-2fa", "--email", "donor@example.com"]).exit_code != 0
    assert runner.invoke(args=["reset-admin-2fa", "--email", "Admin@example.com"]).exit_code == 0
    db.session.expire_all()
    assert _password_step(env)[1].get_json()["two_factor"] == "setup"


def test_production_cannot_disable_two_factor_or_use_admin_demo(env, monkeypatch):
    monkeypatch.setenv("FLASK_ENV", "production")
    monkeypatch.setenv("ADMIN_2FA_REQUIRED", "false")
    app = create_app({"SECRET_KEY": "production-like-secret-key-123", "SQLALCHEMY_DATABASE_URI": "sqlite://"})
    assert app.config["ADMIN_2FA_REQUIRED"] is True

    env["app"].config["ENABLE_DEMO_LOGIN"] = True
    assert env["client"]().post("/api/auth/demo", json={"role": "admin"}).status_code == 403
    assert env["client"]().post("/api/auth/demo", json={"role": "donor"}).status_code == 200


def test_code_matches_reference_values(env, monkeypatch):
    """RFC 6238 ek B örneği (SHA-1), son 6 hane."""
    admin = _user(env, "admin")
    admin.totp_secret_encrypted = two_factor.get_fernet().encrypt(b"GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ").decode()
    db.session.commit()
    monkeypatch.setattr(two_factor.time, "time", lambda: 1111111109)
    assert two_factor.verify_code(admin, "081804") is True
