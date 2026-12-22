import io
import os
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet

from app import create_app, db
from app.models.listing import Listing
from app.models.report import AuditLog, ConsentRecord, HealthReport, ManualVerificationRecord
from app.models.user import User
from app.services.report_service import purge_expired_reports, utc_now


@pytest.fixture
def app_ctx(tmp_path):
    db_file = tmp_path / "test_umut_bagi.db"
    storage_dir = tmp_path / "encrypted_reports"
    fernet_key = Fernet.generate_key().decode("utf-8")

    app = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-secret-key-for-pytest",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "REPORT_ENCRYPTION_KEY": fernet_key,
            "REPORT_RETENTION_DAYS": 30,
            "REPORT_STORAGE_DIR": str(storage_dir),
            "ENABLE_DEMO_LOGIN": False,
            "CSRF_ENABLED": True,
        }
    )

    with app.app_context():
        db.create_all()
        disabled_user = User(
            name="Ayşe Demir",
            email="ayse@example.com",
            role="disabled",
            is_verified=False,
        )
        disabled_user.set_password("TestParola123!")
        donor_user = User(
            name="Mehmet Kaya",
            email="mehmet@example.com",
            role="donor",
            is_verified=False,
        )
        donor_user.set_password("TestParola123!")
        admin_user = User(
            name="Vakıf Yöneticisi",
            email="admin@example.com",
            role="admin",
            is_verified=True,
        )
        admin_user.set_password("TestParola123!")
        db.session.add_all([disabled_user, donor_user, admin_user])
        db.session.commit()

        need_listing = Listing(
            title="Braille Kitap İhtiyacı",
            description="Eğitim materyali desteği talep ediyorum.",
            category="Eğitim",
            status="open",
            approval_status="pending_verification",
            listing_type="need",
            city="İstanbul",
            district="Kadıköy",
            contact_phone="05550001122",
            contact_address="Gizli Açık Adres Mah. No:1",
            created_by=disabled_user.id,
        )
        db.session.add(need_listing)
        db.session.commit()

        yield {
            "app": app,
            "storage_dir": storage_dir,
            "fernet_key": fernet_key,
            "disabled_id": disabled_user.id,
            "donor_id": donor_user.id,
            "admin_id": admin_user.id,
            "listing_id": need_listing.id,
        }

        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app_ctx):
    return app_ctx["app"].test_client()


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


def test_unauthorized_user_cannot_access_admin_report_queue_or_files(client, app_ctx):
    # 1. Giriş yapmadan erişim 401/redirect vermeli
    assert client.get("/api/admin/reports").status_code == 401
    assert client.get("/api/admin/reports/1/view").status_code == 401
    assert client.get("/api/admin/reports/1/download").status_code == 401
    assert client.get("/api/admin/audit-logs").status_code == 401
    assert client.get("/admin").status_code == 302

    # 2. Engelli kullanıcı kendi raporunu yükler
    csrf = login_as(client, "ayse@example.com")
    upload_resp = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(app_ctx["listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "gizli_ad_soyad_rapor.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert upload_resp.status_code == 201
    report_id = upload_resp.get_json()["report"]["id"]

    # 3. Engelli veya bağışçı rolü admin rapor listesine ve dosyaya erişemez (403)
    assert client.get("/api/admin/reports").status_code == 403
    assert client.get(f"/api/admin/reports/{report_id}/view").status_code == 403
    assert client.get(f"/api/admin/reports/{report_id}/download").status_code == 403
    assert client.get("/admin").status_code == 403

    login_as(client, "mehmet@example.com")
    assert client.get("/api/admin/reports").status_code == 403
    assert client.get(f"/api/admin/reports/{report_id}/view").status_code == 403
    assert client.get(f"/api/admin/reports/{report_id}/download").status_code == 403


def test_rejects_non_pdf_and_over_5mb_files(client):
    csrf = login_as(client, "ayse@example.com")

    # Geçersiz uzantı
    resp_txt = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "report": (io.BytesIO(b"duz metin"), "rapor.txt", "text/plain"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert resp_txt.status_code == 400

    # .pdf uzantılı ancak yanlış MIME tipi
    resp_mime = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "report": (io.BytesIO(sample_pdf_bytes()), "sahte.pdf", "text/plain"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert resp_mime.status_code == 400

    # .pdf uzantılı ve application/pdf MIME tipli ancak geçersiz PDF imzası
    resp_magic = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "report": (io.BytesIO(b"bu bir pdf degil"), "sahte.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert resp_magic.status_code == 400

    # 5 MB sınırını aşan dosya (413)
    oversized = b"%PDF-1.4\n" + (b"0" * (5 * 1024 * 1024 + 128))
    resp_large = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "report": (io.BytesIO(oversized), "buyuk.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert resp_large.status_code == 413


def test_upload_requires_consent_checkbox_and_encrypts_file_outside_static(client, app_ctx):
    csrf = login_as(client, "ayse@example.com")

    # Onay kutusu işaretlenmeden yükleme reddedilir
    no_consent = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "false",
            "report": (io.BytesIO(sample_pdf_bytes()), "ayse_tc_12345.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert no_consent.status_code == 400
    assert HealthReport.query.count() == 0
    assert ConsentRecord.query.count() == 0

    # Onay kutusu işaretliyken şifreli kaydedilir
    ok_resp = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(app_ctx["listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "ayse_tc_12345.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf},
        content_type="multipart/form-data",
    )
    assert ok_resp.status_code == 201
    body = ok_resp.get_json()
    assert "incelemeye alındı" in body["message"].lower()
    assert "doğrulandı" not in body["message"].lower()
    assert body["report"]["status"] == "pending"

    report = db.session.get(HealthReport, body["report"]["id"])
    assert report.consent_record_id is not None
    assert "ayse" not in report.storage_filename.lower()
    assert "12345" not in report.storage_filename

    stored_path = app_ctx["storage_dir"] / report.storage_filename
    assert stored_path.exists()
    static_dir = os.path.abspath(os.path.join(app_ctx["app"].root_path, "static"))
    assert os.path.commonpath([str(stored_path.resolve()), static_dir]) != static_dir

    encrypted_bytes = stored_path.read_bytes()
    assert encrypted_bytes != sample_pdf_bytes()
    assert Fernet(app_ctx["fernet_key"].encode("utf-8")).decrypt(encrypted_bytes) == sample_pdf_bytes()


def test_non_admin_cannot_submit_verification_decision_or_approve_listing(client, app_ctx):
    csrf_user = login_as(client, "ayse@example.com")
    up = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(app_ctx["listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "rapor.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    report_id = up.get_json()["report"]["id"]

    # Engelli kullanıcı kendi raporunu doğrulayamaz
    res_disabled = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={"result": "verified", "verification_method": "e-Rapor manuel sorgu"},
        headers={"X-CSRF-Token": csrf_user},
    )
    assert res_disabled.status_code == 403

    # Bağışçı da doğrulayamaz veya ilan onaylayamaz
    csrf_donor = login_as(client, "mehmet@example.com")
    res_donor = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={"result": "verified", "verification_method": "e-Rapor manuel sorgu"},
        headers={"X-CSRF-Token": csrf_donor},
    )
    assert res_donor.status_code == 403

    res_approve = client.post(
        f"/api/listings/admin/listings/{app_ctx['listing_id']}/approve",
        headers={"X-CSRF-Token": csrf_donor},
    )
    assert res_approve.status_code == 403


def test_listing_cannot_be_approved_without_verified_manual_record(client, app_ctx):
    csrf_admin = login_as(client, "admin@example.com")
    listing_id = app_ctx["listing_id"]

    # Doğrulama kaydı yokken onay girişimi reddedilir
    resp = client.post(
        f"/api/listings/admin/listings/{listing_id}/approve",
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert resp.status_code == 400
    assert "doğrulama kaydı olmadan" in resp.get_json()["error"].lower()
    assert db.session.get(Listing, listing_id).approval_status == "pending_verification"


def test_manual_verification_outcomes_audit_logs_and_retention_purge(client, app_ctx):
    # 1. Kullanıcı rapor yükler
    csrf_user = login_as(client, "ayse@example.com")
    up = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(app_ctx["listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "rapor.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    report_id = up.get_json()["report"]["id"]

    # 2. Admin kuyruğu görüntüler (kişisel alanlar yok, manuel etiket var)
    csrf_admin = login_as(client, "admin@example.com")
    queue_resp = client.get("/api/admin/reports?status=pending")
    assert queue_resp.status_code == 200
    queue_data = queue_resp.get_json()
    assert "otomatik yapılmaz" in queue_data["manual_verification_notice"].lower()
    assert len(queue_data["reports"]) == 1
    row = queue_data["reports"][0]
    assert set(["id", "uploaded_at", "status", "user_id", "listing_id"]).issubset(row.keys())
    for forbidden_key in ("name", "email", "tc_no", "tc_hash", "phone", "storage_filename"):
        assert forbidden_key not in row

    # 3. Admin raporu görüntüler ve indirir -> audit log oluşur
    view_resp = client.get(f"/api/admin/reports/{report_id}/view")
    assert view_resp.status_code == 200
    assert view_resp.data == sample_pdf_bytes()

    dl_resp = client.get(f"/api/admin/reports/{report_id}/download")
    assert dl_resp.status_code == 200
    assert dl_resp.data == sample_pdf_bytes()

    # 4a. Önce "Yetersiz belge" kararı test edilir
    insuff_resp = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={
            "result": "insufficient_document",
            "verification_method": "Orijinal belge incelemesi",
            "reference_note": "Admin iç notu: sayfa 2 eksik",
            "verified_at": "2026-12-08",
        },
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert insuff_resp.status_code == 200
    assert db.session.get(Listing, app_ctx["listing_id"]).approval_status == "insufficient_document"

    # 4b. "Doğrulanamadı" kararı ilanı reddeder ve kısa mesaj bildirir (iç referans notu sızmaz)
    unver_resp = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={
            "result": "unverified",
            "verification_method": "e-Rapor manuel sorgu",
            "reference_note": "Gizli iç sorgu kodu 998877",
            "public_reason": "Belge doğrulama kriterlerini karşılamadı.",
        },
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert unver_resp.status_code == 200
    listing_after_reject = db.session.get(Listing, app_ctx["listing_id"])
    assert listing_after_reject.approval_status == "rejected"
    assert listing_after_reject.rejection_reason == "Belge doğrulama kriterlerini karşılamadı."

    # Kullanıcı kendi durumunda iç referans notunu görmez
    login_as(client, "ayse@example.com")
    my_reports = client.get("/api/reports/my").get_json()["reports"]
    assert "998877" not in str(my_reports)

    # 4c. Admin "Doğrulandı" kararı verir -> ilan onaylanır, şifreli dosya hemen silinmez
    csrf_admin = login_as(client, "admin@example.com")
    ver_resp = client.post(
        f"/api/admin/reports/{report_id}/verify",
        json={
            "result": "verified",
            "verification_method": "e-Rapor manuel sorgu",
            "reference_note": "Manuel kontrol tamamlandı",
        },
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert ver_resp.status_code == 200
    report_obj = db.session.get(HealthReport, report_id)
    assert report_obj.status == "verified"
    assert report_obj.retention_expires_at is not None
    assert report_obj.file_deleted_at is None
    stored_path = app_ctx["storage_dir"] / report_obj.storage_filename
    assert stored_path.exists()
    assert db.session.get(Listing, app_ctx["listing_id"]).approval_status == "approved"

    # 5. Audit log kayıtlarının tamamı yazılmış olmalı
    actions = [
        log.action
        for log in AuditLog.query.filter_by(report_id=report_id).order_by(AuditLog.id.asc()).all()
    ]
    assert "report_uploaded" in actions
    assert "report_viewed" in actions
    assert "report_downloaded" in actions
    assert actions.count("report_decision_recorded") == 3

    # 6. Süresi dolmadan purge çalışınca silinmez; süresi dolduktan sonra silinir ve audit log'a yazılır
    assert purge_expired_reports(now=utc_now() + timedelta(days=5)) == []
    assert stored_path.exists()

    purged = purge_expired_reports(now=utc_now() + timedelta(days=31))
    assert purged == [report_id]
    assert not stored_path.exists()
    db.session.refresh(report_obj)
    assert report_obj.file_deleted_at is not None
    assert report_obj.storage_filename is None

    purge_logs = AuditLog.query.filter_by(report_id=report_id, action="report_file_purged").all()
    assert len(purge_logs) == 1

    # Silinen dosya artık görüntülenemez (410)
    assert client.get(f"/api/admin/reports/{report_id}/view").status_code == 410


def test_csrf_demo_gate_admin_registration_block_and_pii_filtering(client, app_ctx):
    # CSRF olmadan yazma isteği 403 döner
    no_csrf = client.post("/api/auth/login", json={"email": "ayse@example.com"})
    assert no_csrf.status_code == 403

    csrf = get_csrf_token(client)
    # Demo girişi ENABLE_DEMO_LOGIN=False iken kapalı
    demo_resp = client.post("/api/auth/demo", json={"role": "admin"}, headers={"X-CSRF-Token": csrf})
    assert demo_resp.status_code == 403

    # Açık kayıt üzerinden admin rolü alınamaz
    admin_reg = client.post(
        "/api/auth/register",
        json={"name": "Kötü Niyetli", "email": "evil@example.com", "role": "admin", "password": "TestParola123!"},
        headers={"X-CSRF-Token": csrf},
    )
    assert admin_reg.status_code == 403

    # Anonim kullanıcı onaylı bile olsa başka bir kullanıcının telefon/adresini göremez
    csrf_admin = login_as(client, "admin@example.com")
    # Önce bir doğrulama kaydı oluşturup ilanı onaylayalım
    csrf_user = login_as(client, "ayse@example.com")
    up = client.post(
        "/api/reports/upload",
        data={
            "consent_accepted": "true",
            "listing_id": str(app_ctx["listing_id"]),
            "report": (io.BytesIO(sample_pdf_bytes()), "rapor.pdf", "application/pdf"),
        },
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    rid = up.get_json()["report"]["id"]

    csrf_admin = login_as(client, "admin@example.com")
    client.post(
        f"/api/admin/reports/{rid}/verify",
        json={"result": "verified", "verification_method": "Orijinal belge"},
        headers={"X-CSRF-Token": csrf_admin},
    )

    # Yeni anonim client
    anon_client = app_ctx["app"].test_client()
    public_listings = anon_client.get("/api/listings").get_json()
    assert len(public_listings) == 1
    assert "contact_phone" not in public_listings[0]
    assert "contact_address" not in public_listings[0]
