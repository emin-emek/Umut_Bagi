import io
import os
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import event, text

import purge_expired_reports as purge_script
from app import create_app, db
from app.models.listing import Listing
from app.models.report import AuditLog, ConsentRecord, HealthReport, ManualVerificationRecord
from app.models.user import User
from app.services.report_service import (
    has_verified_record_for_listing,
    purge_expired_reports,
    utc_now,
)


def _enable_sqlite_foreign_keys(engine):
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


@pytest.fixture
def integrity_env(tmp_path):
    db_file = tmp_path / "test_integrity.db"
    storage_dir = tmp_path / "encrypted_reports"
    upload_dir = tmp_path / "listing_uploads"
    fernet_key = Fernet.generate_key().decode("utf-8")

    app = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-integrity-secret-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "REPORT_ENCRYPTION_KEY": fernet_key,
            "REPORT_RETENTION_DAYS": 30,
            "REPORT_STORAGE_DIR": str(storage_dir),
            "LISTING_UPLOAD_DIR": str(upload_dir),
            "ENABLE_DEMO_LOGIN": False,
            "CSRF_ENABLED": True,
        }
    )

    with app.app_context():
        _enable_sqlite_foreign_keys(db.engine)
        db.create_all()

        # PRAGMA foreign_keys gerçekten aktif mi kontrol et
        fk_state = db.session.execute(text("PRAGMA foreign_keys")).scalar()
        assert fk_state == 1

        disabled_user = User(
            name="Zeynep Yılmaz",
            email="zeynep@example.com",
            role="disabled",
            is_verified=False,
        )
        disabled_user.set_password("TestParola123!")
        disabled_user_2 = User(
            name="Ali Demir",
            email="ali@example.com",
            role="disabled",
            is_verified=True,
        )
        disabled_user_2.set_password("TestParola123!")
        donor_user = User(
            name="Can Bağışçı",
            email="can@example.com",
            role="donor",
            is_verified=False,
        )
        donor_user.set_password("TestParola123!")
        donor_user_2 = User(
            name="Ece Bağışçı",
            email="ece@example.com",
            role="donor",
            is_verified=False,
        )
        donor_user_2.set_password("TestParola123!")
        admin_user = User(
            name="Yönetici",
            email="admin@example.com",
            role="admin",
            is_verified=True,
        )
        admin_user.set_password("TestParola123!")
        db.session.add_all([disabled_user, disabled_user_2, donor_user, donor_user_2, admin_user])
        db.session.commit()

        need_listing = Listing(
            title="Akülü Sandalye İhtiyacı",
            description="Günlük ulaşım için akülü sandalye ihtiyacım var.",
            category="Hareket",
            status="open",
            approval_status="pending_verification",
            listing_type="need",
            city="Ankara",
            district="Çankaya",
            contact_phone="05551112233",
            contact_address="Örnek Mah. No:5",
            created_by=disabled_user.id,
        )
        donation_listing = Listing(
            title="Manuel Tekerlekli Sandalye Bağışı",
            description="Az kullanılmış sağlam sandalye.",
            category="Hareket",
            status="open",
            approval_status="approved",
            listing_type="donation",
            city="İzmir",
            district="Konak",
            created_by=donor_user.id,
        )
        db.session.add_all([need_listing, donation_listing])
        db.session.commit()

        yield {
            "app": app,
            "db_file": db_file,
            "storage_dir": storage_dir,
            "upload_dir": upload_dir,
            "fernet_key": fernet_key,
            "disabled_id": disabled_user.id,
            "disabled_2_id": disabled_user_2.id,
            "donor_id": donor_user.id,
            "donor_2_id": donor_user_2.id,
            "admin_id": admin_user.id,
            "need_listing_id": need_listing.id,
            "donation_listing_id": donation_listing.id,
        }

        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(integrity_env):
    return integrity_env["app"].test_client()


def get_csrf_token(client):
    resp = client.get("/api/auth/csrf-token")
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def login_as(client, email, password="TestParola123!"):
    token = get_csrf_token(client)
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": token},
    )
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


def sample_pdf_bytes():
    return b"%PDF-1.4\n1 0 obj\n<< /Type /Catalog >>\nendobj\ntrailer\n<< >>\n%%EOF\n"


def sample_png_bytes():
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"


def sample_jpeg_bytes():
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00\xff\xd9"


def sample_webp_bytes():
    return b"RIFF\x1a\x00\x00\x00WEBPVP8 \x0e\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00\x00"


# --- GÖREV 1: Kullanıcı silmede FK çakışması ve yetim şifreli rapor dosyaları ---


def test_admin_delete_user_cleans_fk_encrypted_files_and_logs_audit(client, integrity_env):
    csrf_user = login_as(client, "zeynep@example.com")
    up = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(integrity_env["need_listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "rapor.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    report_id = up.get_json()["report"]["id"]
    report = db.session.get(HealthReport, report_id)
    stored_path = integrity_env["storage_dir"] / report.storage_filename
    assert stored_path.exists()

    # Admin bir doğrulama kaydı ekler
    csrf_admin = login_as(client, "admin@example.com")
    ver = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={"result": "verified", "verification_method": "e-Rapor manuel sorgu"},
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert ver.status_code == 200
    assert ManualVerificationRecord.query.filter_by(report_id=report_id).count() == 1
    assert ConsentRecord.query.filter_by(user_id=integrity_env["disabled_id"]).count() == 1

    # PRAGMA foreign_keys=ON altında kullanıcıyı sil (ON DELETE RESTRICT çakışmamalı)
    del_resp = client.delete(
        f"/api/listings/admin/users/{integrity_env['disabled_id']}",
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert del_resp.status_code == 200

    assert db.session.get(User, integrity_env["disabled_id"]) is None
    assert HealthReport.query.filter_by(user_id=integrity_env["disabled_id"]).count() == 0
    assert ManualVerificationRecord.query.filter_by(report_id=report_id).count() == 0
    assert ConsentRecord.query.filter_by(user_id=integrity_env["disabled_id"]).count() == 0
    assert not stored_path.exists()

    # Kullanıcı silme olayı AuditLog'a yazılmış olmalı
    delete_logs = AuditLog.query.filter_by(action="user_deleted").all()
    assert len(delete_logs) == 1
    assert delete_logs[0].actor_user_id == integrity_env["admin_id"]


# --- GÖREV 2: Son doğrulama kararına göre onay kontrolü ---


def test_approval_uses_latest_verification_decision_not_historical(client, integrity_env):
    csrf_user = login_as(client, "zeynep@example.com")
    up = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(integrity_env["need_listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "rapor.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    report_id = up.get_json()["report"]["id"]

    csrf_admin = login_as(client, "admin@example.com")
    # Önce verified kararı
    r1 = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={"result": "verified", "verification_method": "e-Rapor manuel sorgu"},
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert r1.status_code == 200
    assert has_verified_record_for_listing(integrity_env["need_listing_id"]) is True

    # Sonra unverified kararı -> artık hem ilan hem kullanıcı onaylanamamalı
    r2 = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={
            "result": "unverified",
            "verification_method": "e-Rapor manuel sorgu",
            "public_reason": "Belge geçersiz bulundu.",
        },
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert r2.status_code == 200
    assert has_verified_record_for_listing(integrity_env["need_listing_id"]) is False

    approve_resp = client.post(
        f"/api/listings/admin/listings/{integrity_env['need_listing_id']}/approve",
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert approve_resp.status_code == 400

    verify_user_resp = client.post(
        f"/api/listings/admin/users/{integrity_env['disabled_id']}/verify",
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert verify_user_resp.status_code == 400

    # insufficient_document sonrası da reddedilmeli
    r3 = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={"result": "insufficient_document", "verification_method": "Orijinal belge"},
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert r3.status_code == 200
    assert has_verified_record_for_listing(integrity_env["need_listing_id"]) is False
    assert (
        client.post(
            f"/api/listings/admin/listings/{integrity_env['need_listing_id']}/approve",
            headers={"X-CSRF-Token": csrf_admin},
        ).status_code
        == 400
    )
    assert (
        client.post(
            f"/api/listings/admin/users/{integrity_env['disabled_id']}/verify",
            headers={"X-CSRF-Token": csrf_admin},
        ).status_code
        == 400
    )

    # Tekrar verified kararı verilirse en güncel karar verified olur -> ikisi de onaylanabilir
    r4 = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={"result": "verified", "verification_method": "e-Rapor manuel sorgu"},
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert r4.status_code == 200
    assert has_verified_record_for_listing(integrity_env["need_listing_id"]) is True
    assert (
        client.post(
            f"/api/listings/admin/listings/{integrity_env['need_listing_id']}/approve",
            headers={"X-CSRF-Token": csrf_admin},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/listings/admin/users/{integrity_env['disabled_id']}/verify",
            headers={"X-CSRF-Token": csrf_admin},
        ).status_code
        == 200
    )


# --- GÖREV 3: Pending raporlar için retention_expires_at, rollback ve purge betiği ---


def test_pending_report_gets_initial_retention_and_purges_when_expired(client, integrity_env):
    csrf_user = login_as(client, "zeynep@example.com")
    up = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(integrity_env["need_listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "bekleyen.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert up.status_code == 201
    report_id = up.get_json()["report"]["id"]
    report = db.session.get(HealthReport, report_id)

    assert report.status == "pending"
    assert report.retention_expires_at is not None
    delta = report.retention_expires_at - report.uploaded_at
    assert timedelta(days=29, hours=23) <= delta <= timedelta(days=30, minutes=5)

    stored_path = integrity_env["storage_dir"] / report.storage_filename
    assert stored_path.exists()

    # Süresi dolmadan temizlenmez
    assert purge_expired_reports(now=utc_now() + timedelta(days=10)) == []
    assert stored_path.exists()

    # Süresi dolunca pending olsa bile temizlenir
    purged = purge_expired_reports(now=utc_now() + timedelta(days=31))
    assert purged == [report_id]
    assert not stored_path.exists()
    db.session.refresh(report)
    assert report.file_deleted_at is not None
    assert report.storage_filename is None


def test_report_view_and_verify_rollback_on_commit_error(client, integrity_env, monkeypatch):
    csrf_user = login_as(client, "zeynep@example.com")
    up = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(integrity_env["need_listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "rapor.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    report_id = up.get_json()["report"]["id"]
    csrf_admin = login_as(client, "admin@example.com")

    rollback_calls = []
    real_rollback = db.session.rollback

    def tracking_rollback():
        rollback_calls.append(True)
        return real_rollback()

    def failing_commit():
        raise RuntimeError("Simulated DB commit failure")

    monkeypatch.setattr(db.session, "rollback", tracking_rollback)
    monkeypatch.setattr(db.session, "commit", failing_commit)

    view_resp = client.get(f"/api/admin/reports/{report_id}/view")
    assert view_resp.status_code == 500
    assert len(rollback_calls) >= 1

    verify_resp = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={"result": "verified", "verification_method": "e-Rapor manuel sorgu"},
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert verify_resp.status_code == 500
    assert len(rollback_calls) >= 2


def test_purge_expired_reports_script_returns_exit_code(client, integrity_env):
    csrf_user = login_as(client, "zeynep@example.com")
    up = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(integrity_env["need_listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "cron_test.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    report_id = up.get_json()["report"]["id"]
    report = db.session.get(HealthReport, report_id)
    report.retention_expires_at = utc_now() - timedelta(days=1)
    stored_path = integrity_env["storage_dir"] / report.storage_filename
    db.session.commit()

    exit_code = purge_script.main(
        config_override={
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "cron-test-key",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{integrity_env['db_file']}",
            "REPORT_ENCRYPTION_KEY": integrity_env["fernet_key"],
            "REPORT_STORAGE_DIR": str(integrity_env["storage_dir"]),
        }
    )
    assert exit_code == 0
    assert not stored_path.exists()

    # Hata durumunda sıfır dışı çıkış kodu (1) dönmeli
    err_code = purge_script.main(
        config_override={
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SQLALCHEMY_DATABASE_URI": "sqlite:////nonexistent_dir_xyz/bad.db",
        }
    )
    assert err_code == 1


# --- GÖREV 4: Eşleşme validasyonu, atomik eşleştirme ve VARCHAR(20) sınırları ---


def test_create_listing_truncates_contact_phone_to_20_chars(client, integrity_env):
    long_phone = "05551234567890123456789012345"
    csrf_user = login_as(client, "zeynep@example.com")
    resp = client.post(
        "/api/listings",
        json={
            "title": "İşitme Cihazı Pili",
            "description": "Düzenli pil desteğine ihtiyacım var.",
            "category": "Sağlık",
            "listing_type": "need",
            "contact_phone": long_phone,
            "contact_address": "Test Adres",
        },
        headers={"X-CSRF-Token": csrf_user},
    )
    assert resp.status_code == 201
    listing_data = resp.get_json()["listing"]
    assert len(listing_data["contact_phone"]) == 20
    assert listing_data["contact_phone"] == long_phone[:20]

    csrf_donor = login_as(client, "can@example.com")
    resp_donor = client.post(
        "/api/listings",
        json={
            "title": "Baston Bağışı",
            "description": "Katlanabilir beyaz baston.",
            "category": "Görme",
            "listing_type": "donation",
            "contact_phone": long_phone,
        },
        headers={"X-CSRF-Token": csrf_donor},
    )
    assert resp_donor.status_code == 201
    assert len(resp_donor.get_json()["listing"]["contact_phone"]) == 20


def test_match_donation_requires_claimer_fields_and_truncates_limits(client, integrity_env):
    csrf = login_as(client, "ali@example.com")
    donation_id = integrity_env["donation_listing_id"]

    # Eksik alanlar 400 dönmeli
    for payload in [
        {},
        {"claimer_name": "Ali", "claimer_phone": "05551234567", "claimer_address": "   "},
        {"claimer_name": "", "claimer_phone": "05551234567", "claimer_address": "Adres"},
        {"claimer_name": "Ali", "claimer_phone": "", "claimer_address": "Adres"},
    ]:
        bad_resp = client.post(
            f"/api/listings/{donation_id}/match",
            json=payload,
            headers={"X-CSRF-Token": csrf},
        )
        assert bad_resp.status_code == 400

    # Geçerli ama uzun değerler kırpılmalı
    long_name = "A" * 200
    long_phone = "0" * 35
    ok_resp = client.post(
        f"/api/listings/{donation_id}/match",
        json={
            "claimer_name": long_name,
            "claimer_phone": long_phone,
            "claimer_address": "İzmir Konak Mah. No:10",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert ok_resp.status_code == 200
    matched_listing = ok_resp.get_json()["listing"]
    assert len(matched_listing["claimer_name"]) == 150
    assert len(matched_listing["claimer_phone"]) == 20


def test_match_listing_atomic_race_condition_returns_400(client, integrity_env, monkeypatch):
    # İhtiyaç ilanını onaylı hale getirelim
    need_listing = db.session.get(Listing, integrity_env["need_listing_id"])
    need_listing.approval_status = "approved"
    db.session.commit()

    csrf_donor = login_as(client, "can@example.com")
    real_get = db.session.get
    race_triggered = {"done": False}

    def racing_get(entity, ident, *args, **kwargs):
        obj = real_get(entity, ident, *args, **kwargs)
        # match_listing ilanı 'open' olarak okuduğu anda başka bir işlemin DB'de üstlendiğini simüle et
        if entity is Listing and ident == integrity_env["need_listing_id"] and not race_triggered["done"]:
            race_triggered["done"] = True
            with db.engine.begin() as conn:
                conn.execute(
                    text(
                        "UPDATE listings SET status = 'matched', matched_donor_id = :other_id "
                        "WHERE id = :lid"
                    ),
                    {"other_id": integrity_env["donor_2_id"], "lid": ident},
                )
        return obj

    monkeypatch.setattr(db.session, "get", racing_get)

    resp = client.post(
        f"/api/listings/{integrity_env['need_listing_id']}/match",
        json={},
        headers={"X-CSRF-Token": csrf_donor},
    )
    assert resp.status_code == 400
    assert "zaten üstlenilmiş" in resp.get_json()["error"].lower()

    # İlk üstlenen kişinin (donor_2_id) kaydı ezilmemiş olmalı
    db.session.expire_all()
    fresh = real_get(Listing, integrity_env["need_listing_id"])
    assert fresh.status == "matched"
    assert fresh.matched_donor_id == integrity_env["donor_2_id"]


# --- GÖREV 5: Görsel yüklemede magic-bytes doğrulaması ve yetim görsel temizliği ---


def test_listing_image_magic_bytes_validation(client, integrity_env):
    csrf_donor = login_as(client, "can@example.com")

    # 1. Sahte .png uzantılı HTML/metin dosyası reddedilmeli
    fake_png = client.post(
        "/api/listings",
        data={
            "title": "Sahte Görsel Testi",
            "description": "Geçersiz içerik",
            "category": "Genel",
            "listing_type": "donation",
            "image": (io.BytesIO(b"<html><script>alert(1)</script></html>"), "fake.png", "image/png"),
        },
        headers={"X-CSRF-Token": csrf_donor},
        content_type="multipart/form-data",
    )
    assert fake_png.status_code == 400

    # 2. Boş dosya reddedilmeli
    empty_jpg = client.post(
        "/api/listings",
        data={
            "title": "Boş Görsel Testi",
            "description": "Boş içerik",
            "category": "Genel",
            "listing_type": "donation",
            "image": (io.BytesIO(b""), "empty.jpg", "image/jpeg"),
        },
        headers={"X-CSRF-Token": csrf_donor},
        content_type="multipart/form-data",
    )
    assert empty_jpg.status_code == 400

    # 3. Sahte .webp dosyası reddedilmeli
    fake_webp = client.post(
        "/api/listings",
        data={
            "title": "Sahte WebP Testi",
            "description": "Geçersiz webp",
            "category": "Genel",
            "listing_type": "donation",
            "image": (io.BytesIO(b"RIFF\x00\x00\x00\x00XXXX"), "fake.webp", "image/webp"),
        },
        headers={"X-CSRF-Token": csrf_donor},
        content_type="multipart/form-data",
    )
    assert fake_webp.status_code == 400

    # 4. Geçerli PNG, JPEG ve WEBP kabul edilmeli
    for fname, raw, mime in [
        ("valid.png", sample_png_bytes(), "image/png"),
        ("valid.jpg", sample_jpeg_bytes(), "image/jpeg"),
        ("valid.webp", sample_webp_bytes(), "image/webp"),
    ]:
        ok = client.post(
            "/api/listings",
            data={
                "title": f"Geçerli {fname}",
                "description": "Geçerli görsel",
                "category": "Genel",
                "listing_type": "donation",
                "image": (io.BytesIO(raw), fname, mime),
            },
            headers={"X-CSRF-Token": csrf_donor},
            content_type="multipart/form-data",
        )
        assert ok.status_code == 201
        img_url = ok.get_json()["listing"]["image_url"]
        assert img_url.startswith("uploads/listings/")
        saved_name = img_url.split("uploads/listings/")[1]
        assert (integrity_env["upload_dir"] / saved_name).exists()


def test_create_listing_cleans_up_image_on_commit_failure(client, integrity_env, monkeypatch):
    csrf_donor = login_as(client, "can@example.com")
    seen_before_rollback = []

    def failing_commit():
        if integrity_env["upload_dir"].exists():
            seen_before_rollback.extend(list(integrity_env["upload_dir"].iterdir()))
        raise RuntimeError("DB commit failed")

    monkeypatch.setattr(db.session, "commit", failing_commit)

    resp = client.post(
        "/api/listings",
        data={
            "title": "Rollback Görsel Testi",
            "description": "Commit başarısız olursa görsel silinmeli",
            "category": "Genel",
            "listing_type": "donation",
            "image": (io.BytesIO(sample_png_bytes()), "orphan.png", "image/png"),
        },
        headers={"X-CSRF-Token": csrf_donor},
        content_type="multipart/form-data",
    )
    assert resp.status_code == 500
    assert len(seen_before_rollback) == 1

    # Upload dizininde yetim görsel kalmamış olmalı
    assert list(integrity_env["upload_dir"].iterdir()) == []


def test_delete_listing_and_admin_delete_clean_uploaded_images_but_keep_seed(client, integrity_env, tmp_path):
    csrf_donor = login_as(client, "can@example.com")

    # 1. Kullanıcı yüklemesi görsel -> kullanıcı kendi ilanını silince diskten silinir
    up1 = client.post(
        "/api/listings",
        data={
            "title": "Silinecek İlan 1",
            "description": "Kullanıcı silecek",
            "category": "Genel",
            "listing_type": "donation",
            "image": (io.BytesIO(sample_png_bytes()), "user_del.png", "image/png"),
        },
        headers={"X-CSRF-Token": csrf_donor},
        content_type="multipart/form-data",
    )
    assert up1.status_code == 201
    l1_id = up1.get_json()["listing"]["id"]
    l1_file = integrity_env["upload_dir"] / up1.get_json()["listing"]["image_url"].split("uploads/listings/")[1]
    assert l1_file.exists()

    del1 = client.delete(f"/api/listings/{l1_id}", headers={"X-CSRF-Token": csrf_donor})
    assert del1.status_code == 200
    assert not l1_file.exists()

    # 2. Kullanıcı yüklemesi görsel -> admin ilanı silince diskten silinir
    up2 = client.post(
        "/api/listings",
        data={
            "title": "Silinecek İlan 2",
            "description": "Admin silecek",
            "category": "Genel",
            "listing_type": "donation",
            "image": (io.BytesIO(sample_jpeg_bytes()), "admin_del.jpg", "image/jpeg"),
        },
        headers={"X-CSRF-Token": csrf_donor},
        content_type="multipart/form-data",
    )
    assert up2.status_code == 201
    l2_id = up2.get_json()["listing"]["id"]
    l2_file = integrity_env["upload_dir"] / up2.get_json()["listing"]["image_url"].split("uploads/listings/")[1]
    assert l2_file.exists()

    csrf_admin = login_as(client, "admin@example.com")
    del2 = client.delete(f"/api/listings/admin/listings/{l2_id}", headers={"X-CSRF-Token": csrf_admin})
    assert del2.status_code == 200
    assert not l2_file.exists()

    # 3. Seed görseline ve path traversal girişimine dokunulmamalı
    seed_file = tmp_path / "seed_asset.png"
    seed_file.write_bytes(sample_png_bytes())

    seed_listing = Listing(
        title="Seed Görselli İlan",
        description="Seed görseli korunmalı",
        category="Genel",
        status="open",
        approval_status="approved",
        listing_type="donation",
        created_by=integrity_env["donor_id"],
        image_url="img/seed_wheelchair.png",
    )
    traversal_listing = Listing(
        title="Traversal Test İlanı",
        description="Dizin dışına çıkılamamalı",
        category="Genel",
        status="open",
        approval_status="approved",
        listing_type="donation",
        created_by=integrity_env["donor_id"],
        image_url="uploads/listings/../seed_asset.png",
    )
    db.session.add_all([seed_listing, traversal_listing])
    db.session.commit()

    assert (
        client.delete(
            f"/api/listings/admin/listings/{seed_listing.id}",
            headers={"X-CSRF-Token": csrf_admin},
        ).status_code
        == 200
    )
    assert (
        client.delete(
            f"/api/listings/admin/listings/{traversal_listing.id}",
            headers={"X-CSRF-Token": csrf_admin},
        ).status_code
        == 200
    )
    assert seed_file.exists()
