"""Akışlar arası çelişkiler ve düzeltilen hatalar için regresyon testleri."""
import io
import json
import re
import sqlite3
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet
from sqlalchemy.dialects import postgresql

from app import create_app, db, ensure_schema_columns
from app.models import HealthReport, Listing, UploadedDocument, User, VerificationApplication
from app.models.report import ConsentRecord, utc_now
from app.routes import documents as documents_module
from app.security import create_user_session
from app.services import voice_assistant
from app.services.documents.preprocessing import MAX_PDF_PAGE_PIXELS, load_and_preprocess_document
from tests.synthetic_docs import generate_valid_tc, make_png_bytes, make_unknown_photo_image

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def env(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "consistency-test-secret-key-123",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{tmp_path / 'c.db'}",
            "REPORT_ENCRYPTION_KEY": Fernet.generate_key().decode(),
            "REPORT_STORAGE_DIR": str(tmp_path / "enc"),
            "LISTING_UPLOAD_DIR": str(tmp_path / "img"),
            "CSRF_ENABLED": False,
            "EVREN_API_KEY": None,
        }
    )
    with app.app_context():
        db.create_all()
        users = {
            role: User(name=f"{role} Kisi", email=f"{role}@example.com", role=role, is_verified=role == "admin")
            for role in ("disabled", "donor", "admin")
        }
        db.session.add_all(users.values())
        db.session.commit()
        ids = {role: user.id for role, user in users.items()}

        def client(role=None):
            c = app.test_client()
            if role:
                token = create_user_session(ids[role])
                with c.session_transaction() as sess:
                    sess["sid"] = token
                    sess["user_id"] = ids[role]
                    sess["csrf_token"] = "t"
            return c

        yield {"app": app, "ids": ids, "client": client}
        db.session.remove()
        db.engine.dispose()


def _listing(env, listing_type="need", **kwargs):
    owner = "disabled" if listing_type == "need" else "donor"
    values = dict(
        title="İlan", description="d", category="Medikal", approval_status="approved",
        listing_type=listing_type, created_by=env["ids"][owner],
    )
    values.update(kwargs)
    listing = Listing(**values)
    db.session.add(listing)
    db.session.commit()
    return listing


def _application(env, listing_id=None, with_report=True):
    payload = {"consent_accepted": True, "notice_read": True}
    if listing_id:
        payload["listing_id"] = listing_id
    resp = env["client"]("disabled").post("/api/documents/applications", json=payload)
    assert resp.status_code == 201
    app_id = resp.get_json()["application"]["id"]
    if with_report:
        _document(env, app_id, "disability_report", "r" * 64)
    return app_id


def _document(env, app_id, slot, sha, status="processed", **kwargs):
    doc = UploadedDocument(
        application_id=app_id, user_id=env["ids"]["disabled"], slot=slot, file_sha256=sha,
        mime_type="image/png", file_size_bytes=1, predicted_class="OTHER_DOCUMENT",
        processing_status=status, **kwargs,
    )
    db.session.add(doc)
    db.session.commit()
    return doc


def _review(env, app_id, result):
    return env["client"]("admin").post(
        f"/api/admin/document-applications/{app_id}/review",
        json={"result": result, "verification_method": "manuel", "tc_no": generate_valid_tc("123456789")},
    )


def _user(env, role="disabled"):
    db.session.expire_all()
    return db.session.get(User, env["ids"][role])


def test_auth_pages_collect_the_password_the_api_requires(env):
    html = env["client"]().get("/auth/view").get_data(as_text=True)
    script = (ROOT / "app/static/js/main.js").read_text(encoding="utf-8")
    for field in ("login-password", "register-password", "vreg-password"):
        assert re.search(rf'<input type="password" id="{field}"', html)
        assert f'getElementById("{field}")' in script


def test_goodness_points_survive_delivery(env):
    listing = _listing(env, status="matched", matched_donor_id=env["ids"]["donor"], cargo_code_at=utc_now())
    # Kargoya verilen paket puan kazandırır; teslimden sonra puan korunur
    before = _user(env, "donor").get_goodness_points()
    assert env["client"]("disabled").post(f"/api/listings/{listing.id}/close").status_code == 200
    assert before == 50
    assert _user(env, "donor").get_goodness_points() == 50


def test_document_rejection_revokes_verification_and_approve_buttons_accept_documents(env):
    listing = _listing(env, approval_status="pending_verification")
    app_id = _application(env, listing.id)
    assert _review(env, app_id, "verified").status_code == 200
    assert _user(env).is_verified is True

    # Belge başvurusu onayı, yönetici panelindeki elle onay uçlarında da geçerlidir
    admin = env["client"]("admin")
    assert admin.post(f"/api/listings/admin/users/{env['ids']['disabled']}/verify").status_code == 200
    assert admin.post(f"/api/listings/admin/listings/{listing.id}/approve").status_code == 200

    assert _review(env, app_id, "unverified").status_code == 200
    user = _user(env)
    assert user.is_verified is False
    assert user.donation_eligibility_status == "rejected"
    assert admin.post(f"/api/listings/admin/listings/{listing.id}/approve").status_code == 400


def test_report_rejection_keeps_document_based_verification(env):
    assert _review(env, _application(env), "verified").status_code == 200
    consent = ConsentRecord(user_id=env["ids"]["disabled"], consent_version="v", consent_text_hash="h")
    db.session.add(consent)
    db.session.flush()
    report = HealthReport(
        user_id=env["ids"]["disabled"], consent_record_id=consent.id, file_size_bytes=1, user_notice="n"
    )
    db.session.add(report)
    db.session.commit()
    resp = env["client"]("admin").post(
        f"/api/admin/reports/{report.id}/verify",
        json={"result": "unverified", "verification_method": "m"},
    )
    assert resp.status_code == 200
    assert _user(env).is_verified is True


def test_application_without_report_cannot_be_verified(env):
    app_id = _application(env, with_report=False)
    assert _review(env, app_id, "verified").status_code == 400
    assert _review(env, app_id, "insufficient_document").status_code == 200


def test_decided_application_is_locked_and_new_one_keeps_eligibility(env):
    app_id = _application(env)
    _review(env, app_id, "verified")
    client = env["client"]("disabled")
    assert client.post(f"/api/documents/applications/{app_id}/evaluate", json={}).status_code == 409
    assert client.post(f"/api/documents/applications/{app_id}/upload", data={"slot": "disability_report"}).status_code == 409
    _application(env, with_report=False)
    assert _user(env).donation_eligibility_status == "eligible"


def test_new_application_reopens_rejected_listing(env):
    listing = _listing(env, approval_status="rejected", rejection_reason="eski")
    _application(env, listing.id)
    db.session.expire_all()
    assert listing.approval_status == "pending_verification"
    assert listing.rejection_reason is None


def test_replaced_and_purged_documents_can_be_reuploaded(env, monkeypatch):
    import hashlib

    from tests.synthetic_docs import make_other_document_image, make_png_bytes

    raw = make_png_bytes(make_other_document_image("invoice").resize((300, 400)))
    sha = hashlib.sha256(raw).hexdigest()

    class Reached(Exception):
        pass

    def fake_analyze(**_kwargs):
        raise Reached("ocr")

    monkeypatch.setattr(documents_module, "analyze_validated_upload", fake_analyze)
    client = env["client"]("disabled")

    def upload(app_id):
        # 500: tekrar engeline takılmadan (sahte) analiz adımına ulaşıldı
        return client.post(
            f"/api/documents/applications/{app_id}/upload",
            data={"slot": "disability_report", "file": (io.BytesIO(raw), "a.png", "image/png")},
        ).status_code

    current = _application(env, with_report=False)
    _document(env, current, "disability_report", sha)
    assert upload(current) == 200

    replaced = _application(env, with_report=False)
    _document(env, replaced, "disability_report", sha, uploaded_at=utc_now() - timedelta(minutes=5))
    _document(env, replaced, "disability_report", "b" * 64)
    assert upload(replaced) == 500

    purged = _application(env, with_report=False)
    _document(env, purged, "disability_report", sha, file_deleted_at=utc_now())
    assert upload(purged) == 500


def test_new_upload_invalidates_previous_consistency_result(env):
    from tests.synthetic_docs import image_to_pdf_bytes, make_other_document_image

    app_id = _application(env, with_report=False)
    application = db.session.get(VerificationApplication, app_id)
    application.document_consistency_status = "MATCH"
    application.consistency_summary_json = "{}"
    db.session.commit()

    import pymupdf

    pdf = pymupdf.open()
    pdf.new_page().insert_text((50, 72), "Fatura belgesi toplam tutar KDV tarih ve imza alanlari burada")
    resp = env["client"]("disabled").post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "disability_report", "file": (io.BytesIO(pdf.tobytes()), "a.pdf", "application/pdf")},
    )
    assert resp.status_code == 201, resp.get_json()
    body = resp.get_json()["application"]
    assert body["document_consistency_status"] == "pending"
    assert "disability_report" in body["documents"]
    assert _user(env).document_consistency_status == "pending"


def test_deleting_user_reopens_matches_and_erases_personal_data(env):
    contact = dict(
        matched_donor_id=env["ids"]["disabled"], claimer_name="Gizli", claimer_phone="0555", claimer_address="Adres"
    )
    matched = _listing(env, "donation", status="matched", **contact)
    closed = _listing(env, "donation", status="closed", **contact)
    resp = env["client"]("admin").delete(f"/api/listings/admin/users/{env['ids']['disabled']}")
    assert resp.status_code == 200
    db.session.expire_all()
    assert (matched.status, closed.status) == ("open", "closed")
    for listing in (matched, closed):
        assert listing.matched_donor_id is None
        assert listing.claimer_name is listing.claimer_phone is listing.claimer_address is None


def test_deleting_listing_detaches_applications(env):
    listing = _listing(env)
    app_id = _application(env, listing.id)
    assert env["client"]("disabled").delete(f"/api/listings/{listing.id}").status_code == 200
    db.session.expire_all()
    assert db.session.get(VerificationApplication, app_id).listing_id is None


def test_admin_reset_only_applies_to_active_matches(env):
    closed = _listing(env, status="closed", matched_donor_id=env["ids"]["donor"])
    assert env["client"]("admin").post(f"/api/listings/admin/listings/{closed.id}/reset").status_code == 400
    stats = env["client"]("admin").get("/api/listings/admin/data").get_json()["stats"]
    assert (stats["matched_listings"], stats["closed_listings"]) == (0, 1)


def test_matched_donor_keeps_access_while_listing_is_under_review(env):
    listing = _listing(
        env, status="matched", matched_donor_id=env["ids"]["donor"], approval_status="pending_verification"
    )
    assert [l["id"] for l in env["client"]("donor").get("/api/listings").get_json()] == [listing.id]
    assert env["client"]().get("/api/listings").get_json() == []


def test_malformed_json_never_causes_server_error(env):
    anon, donor, disabled = env["client"](), env["client"]("donor"), env["client"]("disabled")
    assert anon.post("/api/auth/login", json=[1]).status_code == 400
    assert anon.post("/api/auth/register", json={"name": {"a": 1}, "email": 5}).status_code == 400
    resp = donor.post("/api/listings", json={"title": "x" * 400, "description": 5, "category": "c"})
    assert resp.status_code == 201
    assert len(resp.get_json()["listing"]["title"]) == 255
    assert donor.post("/api/listings", json={"title": [1], "description": "d", "category": "c"}).status_code == 400
    resp = disabled.post(
        "/api/voice/parse",
        json={"transcript": "pil", "current_draft": {"specs": "x", "urgency_score": "abc", "city": 5}},
    )
    assert resp.status_code == 200


def test_listing_image_limit_and_long_filename(env):
    png = b"\x89PNG\r\n\x1a\n"
    fields = {"title": "t", "description": "d", "category": "c"}
    client = env["client"]("donor")
    big = client.post("/api/listings", data={**fields, "image": (io.BytesIO(png + b"0" * 5 * 1024 * 1024), "a.png")})
    assert big.status_code == 413
    ok = client.post("/api/listings", data={**fields, "image": (io.BytesIO(make_png_bytes(make_unknown_photo_image())), "a" * 300 + ".png")})
    assert ok.status_code == 201
    assert len(ok.get_json()["listing"]["image_url"]) <= 255


def test_oversized_pdf_page_is_rendered_within_pixel_budget():
    import pymupdf

    pdf = pymupdf.open()
    pdf.new_page(width=8000, height=8000)
    page = load_and_preprocess_document(pdf.tobytes(), is_pdf=True)[0]
    height, width = page.original_rgb.shape[:2]
    assert height * width <= MAX_PDF_PAGE_PIXELS * 1.01


def test_voice_helpers():
    title = voice_assistant._parse_with_fallback("İzmir'den tekerlekli sandalye", "need")["draft"]["title"]
    assert title.startswith("İzmir'de Tekerlekli")
    assert voice_assistant._locative("Gaziantep") == "Gaziantep'te"
    assert voice_assistant._locative("Muratpaşa") == "Muratpaşa'da"


def test_draft_is_masked_before_leaving_the_server(monkeypatch):
    sent = {}

    def fake_urlopen(req, **_kwargs):
        sent["body"] = req.data.decode("utf-8")
        raise ConnectionResetError("koptu")

    monkeypatch.setattr(voice_assistant.urllib.request, "urlopen", fake_urlopen)
    result = voice_assistant.analyze_voice_transcript(
        "sandalye", "need", {"raw_notes": "telefonum 0532 123 45 67", "specs": {"n": "a@b.com"}}, api_key="k"
    )
    prompt = json.loads(sent["body"])["messages"][1]["content"]
    assert "0532" not in prompt and "a@b.com" not in prompt
    assert result["engine"] == "fallback" and result["fallback_on_error"] is True


def test_reference_sql_matches_models_and_loads_seed():
    conn = sqlite3.connect(":memory:")
    conn.executescript((ROOT / "schema.sql").read_text(encoding="utf-8"))
    conn.executescript((ROOT / "seed.sql").read_text(encoding="utf-8"))
    for table in db.metadata.sorted_tables:
        columns = {row[1] for row in conn.execute(f"PRAGMA table_info({table.name})")}
        assert columns == {c.name for c in table.columns}, table.name
    conn.close()


def test_schema_upgrade_uses_postgres_compatible_datetime_type():
    assert "DATETIME" not in db.DateTime().compile(dialect=postgresql.dialect())
    assert "DATETIME\"" not in (ROOT / "app/__init__.py").read_text(encoding="utf-8")


def test_create_admin_command(env):
    runner = env["app"].test_cli_runner()
    args = ["create-admin", "--email", "Yeni@Example.com", "--name", "Yeni", "--password"]
    assert runner.invoke(args=args + ["kisa"]).exit_code != 0
    assert runner.invoke(args=args + ["UzunParola1!"]).exit_code == 0
    resp = env["client"]().post("/api/auth/login", json={"email": "yeni@example.com", "password": "UzunParola1!"})
    assert resp.status_code == 200
    assert resp.get_json()["user"]["role"] == "admin"


def test_pages_load_no_third_party_assets(env):
    """Ziyaretçi IP'si üçüncü taraflara gitmemeli; sayfadaki tüm stil ve betikler yerelden sunulmalı."""
    client = env["client"]("admin")
    for page in ("/", "/auth/view", "/listings-view", "/admin", "/aydinlatma"):
        html = client.get(page).get_data(as_text=True)
        assets = [a for a in re.findall(r"<(?:script|link|img)[^>]*?(?:src|href)=\"([^\"]*)\"", html) if a]
        assert any("css/style.css" in asset for asset in assets)
        for asset in assets:
            assert asset.startswith("/"), asset
            assert client.get(asset).status_code == 200, asset

    vendor = ROOT / "app" / "static" / "vendor"
    for css in (vendor / "fonts" / "fonts.css", vendor / "fontawesome" / "css" / "all.min.css"):
        urls = re.findall(r"url\(['\"]?([^)'\"]+\.woff2)", css.read_text(encoding="utf-8"))
        assert urls
        assert all((css.parent / url).resolve().is_file() for url in urls)


def test_home_lists_open_listings_only_for_members(env):
    guest = env["client"]().get("/").get_data(as_text=True)
    assert "home-needs" not in guest and "İlanlara göz at" in guest and 'id="home-feature"' in guest
    member = env["client"]("donor").get("/").get_data(as_text=True)
    assert "home-needs" in member and "home-donations" in member


def test_every_dialog_is_labelled_and_closable_with_keyboard(env):
    """Ortak klavye desteği (main.js) her pencerede ad ve kapatma düğmesi bulunmasına dayanır."""
    client = env["client"]("admin")
    total = 0
    for page in ("/auth/view", "/listings-view", "/admin"):
        html = client.get(page).get_data(as_text=True)
        dialogs = html.split('role="dialog"')[1:]
        total += len(dialogs)
        assert html.count("data-modal-close") == len(dialogs)
        for dialog in dialogs:
            assert "data-modal-close" in dialog
            label = re.search(r'aria-labelledby="([^"]+)"', dialog.split(">", 1)[0]).group(1)
            assert f'id="{label}"' in html
    assert total == 10


def test_schema_upgrade_adds_indexes_to_existing_tables(tmp_path):
    db_file = tmp_path / "eski.db"
    schema = (ROOT / "schema.sql").read_text(encoding="utf-8")
    expected = {index.name for table in db.metadata.sorted_tables for index in table.indexes}
    assert expected == set(re.findall(r"CREATE INDEX IF NOT EXISTS (\w+)", schema))
    conn = sqlite3.connect(db_file)
    conn.executescript(re.sub(r"CREATE INDEX[^;]+;", "", schema))
    conn.close()
    app = create_app({"TESTING": True, "SECRET_KEY": "x" * 32, "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}"})
    ensure_schema_columns(app)
    ensure_schema_columns(app)
    with app.app_context():
        db.engine.dispose()
    conn = sqlite3.connect(db_file)
    found = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'index' AND sql IS NOT NULL")}
    conn.close()
    assert expected <= found


def test_notice_mentions_backups_only_when_they_exist(env):
    def page():
        return env["client"]().get("/aydinlatma").get_data(as_text=True)

    env["app"].config["BACKUP_RETENTION_DAYS"] = 0
    assert "yedeklerde" not in page()
    env["app"].config["BACKUP_RETENTION_DAYS"] = 14
    assert "yedeklerde en fazla 14 gün" in page()
