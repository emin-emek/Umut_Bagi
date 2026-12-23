import io
import os
import unicodedata
from datetime import timedelta

import pytest
from cryptography.fernet import Fernet

from app import create_app, db
from app.models.document_verification import UploadedDocument, VerificationApplication
from app.models.listing import Listing
from app.models.report import AuditLog
from app.models.user import User
from app.security import reset_rate_limits
from app.services.documents.classifier import HybridDocumentClassifier
from app.services.documents.consistency import USER_MESSAGES, account_name_in_text, check_report_against_account
from app.services.documents.extractors import (
    extract_disability_report,
    validate_tc_kimlik_no,
)
from app.services.documents.file_security import sanitize_log_text
from app.services.documents.ocr_engine import OCRResult, OCRWord, TesseractOCREngine
from app.services.documents.pipeline import analyze_document_bytes
from app.services.report_service import purge_expired_reports, utc_now
from tests.synthetic_docs import (
    generate_valid_tc,
    image_to_pdf_bytes,
    make_disability_report_image,
    make_driver_license_image,
    make_jpeg_bytes,
    make_other_document_image,
    make_passport_image,
    make_png_bytes,
    make_tc_id_back_image,
    make_tc_id_front_image,
    make_unknown_photo_image,
    make_unreadable_document_image,
)


@pytest.fixture
def doc_app_ctx(tmp_path):
    db_file = tmp_path / "test_doc_verify.db"
    storage_dir = tmp_path / "encrypted_reports"
    fernet_key = Fernet.generate_key().decode("utf-8")

    app = create_app(
        {
            "TESTING": True,
            "ADMIN_2FA_REQUIRED": False,
            "SECRET_KEY": "test-doc-verify-secret-key-1234",
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SQLALCHEMY_TRACK_MODIFICATIONS": False,
            "REPORT_ENCRYPTION_KEY": fernet_key,
            "REPORT_RETENTION_DAYS": 30,
            "REPORT_STORAGE_DIR": str(storage_dir),
            "DOC_MAX_IMAGE_BYTES": 10 * 1024 * 1024,
            "DOC_MAX_PDF_BYTES": 20 * 1024 * 1024,
            "DOC_MAX_PDF_PAGES": 10,
            "DOC_UPLOAD_RATE_LIMIT": 40,
            "DOC_UPLOAD_RATE_WINDOW_SECONDS": 60,
            "DOC_DAILY_USER_UPLOAD_LIMIT": 50,
            "ENABLE_DEMO_LOGIN": False,
            "CSRF_ENABLED": True,
        }
    )

    with app.app_context():
        reset_rate_limits(app)
        db.create_all()

        disabled_user = User(name="Ayşe Demir", email="ayse.doc@example.com", role="disabled", is_verified=False)
        disabled_user.set_password("TestParola123!")
        donor_user = User(name="Mehmet Kaya", email="mehmet.doc@example.com", role="donor", is_verified=False)
        donor_user.set_password("TestParola123!")
        admin_user = User(name="Vakıf Yöneticisi", email="admin.doc@example.com", role="admin", is_verified=True)
        admin_user.set_password("TestParola123!")
        db.session.add_all([disabled_user, donor_user, admin_user])
        db.session.commit()

        need_listing = Listing(
            title="İşitme Cihazı İhtiyacı",
            description="İşitme cihazı desteği talep ediyorum.",
            category="Medikal",
            status="open",
            approval_status="pending_verification",
            listing_type="need",
            city="Ankara",
            district="Çankaya",
            contact_phone="05551112233",
            contact_address="Örnek Mah. No:7",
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

        reset_rate_limits(app)
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(doc_app_ctx):
    return doc_app_ctx["app"].test_client()


def _login(client, email, password="TestParola123!"):
    token = client.get("/api/auth/csrf-token").get_json()["csrf_token"]
    resp = client.post(
        "/api/auth/login",
        json={"email": email, "password": password},
        headers={"X-CSRF-Token": token},
    )
    assert resp.status_code == 200
    return resp.get_json()["csrf_token"]


# --- 1. T.C. Kimlik Numarası Biçimsel ve Algoritmik Kontrolü ---


def test_tc_kimlik_no_algorithmic_validation():
    valid_tc = generate_valid_tc("123456789")
    ok, reason = validate_tc_kimlik_no(valid_tc)
    assert ok is True
    assert reason == "format_and_checksum_valid"

    assert validate_tc_kimlik_no("02345678901")[0] is False  # İlk hane 0
    assert validate_tc_kimlik_no("1234567890")[0] is False  # 10 hane
    assert validate_tc_kimlik_no("123456789012")[0] is False  # 12 hane
    # 10. hane bozulmuş
    bad_10 = valid_tc[:9] + str((int(valid_tc[9]) + 1) % 10) + valid_tc[10]
    assert validate_tc_kimlik_no(bad_10)[0] is False
    # 11. hane bozulmuş
    bad_11 = valid_tc[:10] + str((int(valid_tc[10]) + 1) % 10)
    assert validate_tc_kimlik_no(bad_11)[0] is False


# --- 2. 8 Belge Sınıfı & OTHER_DOCUMENT vs UNKNOWN vs UNREADABLE Ayrımı ---


def test_eight_document_classes_with_real_local_ocr():
    tc = generate_valid_tc("234567891")
    cases = [
        ("TC_ID_FRONT", make_png_bytes(make_tc_id_front_image(tc, "AYŞE", "DEMİR", "14.05.1992")), False),
        ("TC_ID_BACK", make_png_bytes(make_tc_id_back_image(tc, "AYSE", "DEMIR", "920514")), False),
        ("DISABILITY_REPORT", make_png_bytes(make_disability_report_image(tc, "AYŞE DEMİR")), False),
        ("PASSPORT", make_png_bytes(make_passport_image("YILMAZ", "MEHMET")), False),
        ("DRIVER_LICENSE", make_png_bytes(make_driver_license_image("KAYA", "CAN")), False),
        ("OTHER_DOCUMENT", make_png_bytes(make_other_document_image("invoice")), False),
        ("UNKNOWN", make_jpeg_bytes(make_unknown_photo_image(0)), False),
        ("UNREADABLE", make_png_bytes(make_unreadable_document_image(make_tc_id_front_image(tc), "blur")), False),
    ]

    for expected_cls, raw_bytes, is_pdf in cases:
        res = analyze_document_bytes(raw_bytes=raw_bytes, is_pdf=is_pdf, slot="id_front")
        assert res.classification.predicted_class == expected_cls, (
            f"Beklenen {expected_cls}, gelen {res.classification.predicted_class} "
            f"(conf={res.classification.confidence}, reasons={res.classification.reasons})"
        )
        assert 0.0 <= res.classification.confidence <= 1.0


# --- 3. Tutarlılık Kontrolü, Tek Karakter OCR Toleransı ve Düşük Güven Politikası ---


def test_report_is_compared_with_the_account_name():
    tc = generate_valid_tc("345678912")

    def _doc(name="AYSE DEMIR", tc_no=tc, valid=True, cls="DISABILITY_REPORT", tier="high"):
        fields = {"tc_no": {"value": tc_no, "valid_format": valid}, "full_name": {"value": name}}
        return {"predicted_class": cls, "confidence_tier": tier, "extracted": {"fields": fields}}

    def status(doc, account="Ayşe Demir"):
        return check_report_against_account(doc, account).status

    assert status(_doc()) == "MATCH"  # Türkçe/ASCII farkı eşleşmeyi bozmaz
    assert status(_doc(name="AYSE DEMIB")) == "MANUAL_REVIEW"  # Tek karakter OCR hatası ret değildir
    assert status(_doc(name="MEHMET YILMAZ")) == "MISMATCH"
    assert status(_doc(name="DEMİR AYŞE")) == "MATCH"  # Soyadı önce yazılmış
    assert status(_doc(), account="ayşe DEMİR") == "MATCH"
    assert status(_doc(name="AYŞE NUR DEMİR")) == "MANUAL_REVIEW"
    # Ad yanlış yerden okunmuş ama raporda geçiyorsa "eşleşmiyor" denmez
    elsewhere = _doc(name="MEHMET YILMAZ")
    elsewhere["extracted"]["account_name_in_text"] = True
    assert status(elsewhere) == "MANUAL_REVIEW"
    assert status(_doc(valid=False)) == "MANUAL_REVIEW"
    assert status(_doc(tier="low")) == "MANUAL_REVIEW"
    assert status(_doc(tc_no=None)) == "INCOMPLETE"
    assert status(_doc(name=None)) == "INCOMPLETE"
    assert status(None) == "INCOMPLETE"
    assert status(_doc(cls="UNREADABLE")) == "UNREADABLE"
    assert status(_doc(cls="PASSPORT")) == "MANUAL_REVIEW"


@pytest.mark.parametrize("line", [
    "Adı Soyadı: AYŞE DEMİR Baba Adı: MEHMET", "Adı Soyadı : AYŞE DEMİR Doğum Tarihi: 14.05.2016",
    "Adı: AYŞE Soyadı: DEMİR", unicodedata.normalize("NFD", "Adı Soyadı: AYŞE DEMİR"),
])
def test_name_is_not_mixed_with_the_next_column(line):
    words = [OCRWord(text=w, confidence=0.95, bbox=(0, 0, 1, 1)) for w in line.split()]
    fields = extract_disability_report(OCRResult(full_text=line, words=words, avg_confidence=0.95))["fields"]
    assert fields["full_name"]["value"] == "AYŞE DEMİR"


def test_account_name_is_searched_in_the_whole_report():
    text = "Hasta: DEMİR AYŞE\nBaba Adı: MEHMET"
    assert account_name_in_text(text, "ayşe demir")
    assert not account_name_in_text(text, "Zeynep Kaya")
    assert not account_name_in_text(text, "Ayşe")
    for written in ("A Y Ş E  D E M İ R", "AYŞEDEMİR", "AYŞE\nBaba Adı\nDEMİR"):
        assert account_name_in_text(written, "Ayşe Demir")
    assert not account_name_in_text("AYŞE " + "kelime " * 20 + "DEMİR", "Ayşe Demir")


def test_page_image_is_read_when_pdf_text_layer_is_broken():
    import pymupdf

    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_image(page.rect, stream=make_png_bytes(make_disability_report_image(generate_valid_tc("123456789"), "AYŞE DEMİR")))
    page.insert_text((50, 50), "ENGELLI SAGLIK KURULU RAPORU\nAdi Soyadi: AYxxE DExxR\nRapor No: 12345\nRapor Tarihi: 18.03.2025",
                     render_mode=3)
    raw = pdf.tobytes()
    mine = analyze_document_bytes(raw, True, "disability_report", account_name="ayşe demir")
    assert mine.ocr.used_embedded_text and mine.classification.predicted_class == "DISABILITY_REPORT"
    assert mine.extracted_fields["account_name_in_text"] is True
    other = analyze_document_bytes(raw, True, "disability_report", account_name="Zeynep Kaya")
    assert other.extracted_fields["account_name_in_text"] is False


# --- 4. Uçtan Uca API Akışı, Şifreleme, Bağımsız Durumlar ve KVKK ---


def test_end_to_end_matching_application_and_independent_official_review(client, doc_app_ctx):
    tc = generate_valid_tc("456789123")
    report_bytes = image_to_pdf_bytes(
        [make_disability_report_image(tc, "AYŞE DEMİR", "14.05.1992", "18.03.2025", "ER-2025-7712", "%65", "Sürekli")]
    )

    csrf_user = _login(client, "ayse.doc@example.com")

    # KVKK onayı olmadan reddedilir
    no_consent = client.post(
        "/api/documents/applications",
        json={"consent_accepted": False},
        headers={"X-CSRF-Token": csrf_user},
    )
    assert no_consent.status_code == 400

    # Başvuru başlat
    create_resp = client.post(
        "/api/documents/applications",
        json={"consent_accepted": True, "notice_read": True, "listing_id": doc_app_ctx["listing_id"]},
        headers={"X-CSRF-Token": csrf_user},
    )
    assert create_resp.status_code == 201
    app_id = create_resp.get_json()["application"]["id"]

    def _upload(raw, filename, mime):
        return client.post(
            f"/api/documents/applications/{app_id}/upload",
            data={"slot": "disability_report", "file": (io.BytesIO(raw), filename, mime)},
            headers={"X-CSRF-Token": csrf_user},
            content_type="multipart/form-data",
        )

    up = _upload(report_bytes, "engelli_raporu.pdf", "application/pdf")
    assert up.status_code == 201, up.get_json()
    assert up.get_json()["duplicate"] is False
    assert len(up.get_json()["steps"]) == 4

    # Aynı dosyanın FARKLI İSİMLE tekrar yüklenmesi -> SHA-256 yakalar, tekrar OCR çalıştırmaz
    dup_resp = _upload(report_bytes, "yeni_isim.pdf", "application/pdf")
    assert dup_resp.status_code == 200
    assert dup_resp.get_json()["duplicate"] is True

    # Tutarlılık kontrolünü çalıştır
    eval_resp = client.post(
        f"/api/documents/applications/{app_id}/evaluate",
        json={},
        headers={"X-CSRF-Token": csrf_user},
    )
    assert eval_resp.status_code == 200
    eval_data = eval_resp.get_json()
    assert eval_data["consistency"]["status"] == "MATCH"
    assert eval_data["message"] == USER_MESSAGES["MATCH"]

    # KRİTİK: MATCH olsa dahi resmî doğrulama yapılmamıştır, kullanıcı otomatik onaylanmaz!
    user_obj = db.session.get(User, doc_app_ctx["disabled_id"])
    assert user_obj.is_verified is False
    assert user_obj.document_consistency_status == "MATCH"
    assert user_obj.disability_report_status == "recognized"
    assert user_obj.donation_eligibility_status == "pending_manual_review"
    assert user_obj.verification_reviewed_at is None

    # Şifreli dosyalar app/static dışında ve şifreli saklanmalı; T.C. hiçbir logda olmamalı
    docs = UploadedDocument.query.filter_by(application_id=app_id).all()
    assert len(docs) == 1
    static_dir = os.path.abspath(os.path.join(doc_app_ctx["app"].root_path, "static"))
    for d in docs:
        path = doc_app_ctx["storage_dir"] / d.storage_filename
        assert path.exists()
        assert os.path.commonpath([str(path.resolve()), static_dir]) != static_dir
        assert tc not in (d.extracted_fields_encrypted or "")
        assert tc not in (d.extracted_summary_json or "")

    for log in AuditLog.query.all():
        assert tc not in (log.details or "")

    # Yönetici olmayan kullanıcı admin belge kuyruğuna ve dosyalara erişemez (403)
    assert client.get("/api/admin/document-applications").status_code == 403
    assert client.get(f"/api/admin/document-applications/{app_id}/documents/{docs[0].id}/view").status_code == 403

    # Yönetici kuyruğu görüntüler, belgeyi açar (audit log oluşur) ve manuel onay kaydeder
    csrf_admin = _login(client, "admin.doc@example.com")
    queue = client.get("/api/admin/document-applications").get_json()
    assert len(queue["applications"]) == 1
    assert tc not in str(queue)

    view_resp = client.get(f"/api/admin/document-applications/{app_id}/documents/{docs[0].id}/view")
    assert view_resp.status_code == 200
    assert view_resp.data == report_bytes

    stored_path = doc_app_ctx["storage_dir"] / docs[0].storage_filename

    review_resp = client.post(
        f"/api/admin/document-applications/{app_id}/review",
        json={"result": "verified", "verification_method": "e-Rapor manuel sorgu", "verified_at": "2026-12-20", "tc_no": tc},
        headers={"X-CSRF-Token": csrf_admin},
    )
    assert review_resp.status_code == 200

    db.session.refresh(user_obj)
    assert user_obj.is_verified is True
    assert user_obj.donation_eligibility_status == "eligible"
    assert user_obj.disability_report_status == "officially_verified"
    assert user_obj.verification_reviewer_id == doc_app_ctx["admin_id"]
    assert user_obj.verification_reviewed_at is not None
    assert db.session.get(Listing, doc_app_ctx["listing_id"]).approval_status == "approved"

    # Karar verilince dosya ve okunan bilgiler saklama süresi beklenmeden silinir
    db.session.expire_all()
    doc = db.session.get(UploadedDocument, docs[0].id)
    assert not stored_path.exists()
    assert doc.file_deleted_at is not None
    assert doc.storage_filename is None and doc.extracted_fields_encrypted is None


# --- 5. Güvenlik ve Hata Testleri ---


def test_security_and_error_cases(client, doc_app_ctx):
    csrf_user = _login(client, "ayse.doc@example.com")
    app_id = client.post(
        "/api/documents/applications",
        json={"consent_accepted": True, "notice_read": True},
        headers={"X-CSRF-Token": csrf_user},
    ).get_json()["application"]["id"]

    # 1) Desteklenmeyen format (.exe / .txt)
    r_ext = client.post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "disability_report", "file": (io.BytesIO(b"hello"), "not_allowed.txt", "text/plain")},
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert r_ext.status_code == 400

    # 2) Uzantı sahteciliği / bozuk görsel içeriği
    r_corrupt = client.post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "disability_report", "file": (io.BytesIO(b"\x89PNG\r\n\x1a\nCORRUPT"), "bozuk.png", "image/png")},
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert r_corrupt.status_code == 400

    # 3) Bozuk PDF
    r_bad_pdf = client.post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "disability_report", "file": (io.BytesIO(b"%PDF-1.4\nbrokendata"), "bozuk.pdf", "application/pdf")},
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert r_bad_pdf.status_code == 400

    # 4) 10 sayfayı aşan PDF (11 sayfa)
    tiny_img = make_other_document_image("invoice").resize((300, 400))
    pdf_11_pages = image_to_pdf_bytes([tiny_img] * 11)
    r_pages = client.post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "disability_report", "file": (io.BytesIO(pdf_11_pages), "cok_sayfa.pdf", "application/pdf")},
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert r_pages.status_code == 400
    assert "10 sayfa" in r_pages.get_json()["error"]

    # 5) Aşırı büyük görsel (>10 MB) -> 413
    oversized_png = b"\x89PNG\r\n\x1a\n" + (b"\x00" * (10 * 1024 * 1024 + 64))
    r_big_img = client.post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "disability_report", "file": (io.BytesIO(oversized_png), "dev.png", "image/png")},
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert r_big_img.status_code == 413

    # 6) Kimlik belgesi tanınırsa dosya hiç saklanmaz
    stored_before = set(os.listdir(doc_app_ctx["storage_dir"])) if doc_app_ctx["storage_dir"].exists() else set()
    for id_bytes in (
        make_png_bytes(make_passport_image("YILMAZ", "MEHMET")),
        make_png_bytes(make_tc_id_front_image(generate_valid_tc("567891234"), "AYŞE", "DEMİR", "14.05.1992")),
        make_png_bytes(make_tc_id_back_image(generate_valid_tc("567891234"), "AYSE", "DEMIR", "920514")),
    ):
        r_id = client.post(
            f"/api/documents/applications/{app_id}/upload",
            data={"slot": "disability_report", "file": (io.BytesIO(id_bytes), "kimlik.png", "image/png")},
            headers={"X-CSRF-Token": csrf_user},
            content_type="multipart/form-data",
        )
        assert r_id.status_code == 400
        assert r_id.get_json()["error"] == USER_MESSAGES["IDENTITY_DOCUMENT"]
    assert UploadedDocument.query.count() == 0
    stored_after = set(os.listdir(doc_app_ctx["storage_dir"])) if doc_app_ctx["storage_dir"].exists() else set()
    assert stored_after == stored_before

    # Eski kimlik alanları artık kabul edilmez
    r_slot = client.post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "id_front", "file": (io.BytesIO(b"x"), "a.png", "image/png")},
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert r_slot.status_code == 400

    # 7) Okunamayan belge
    tc = generate_valid_tc("567891234")
    blur_bytes = make_png_bytes(make_unreadable_document_image(make_tc_id_front_image(tc), "blur"))
    r_blur = client.post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "disability_report", "file": (io.BytesIO(blur_bytes), "bulanik.png", "image/png")},
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert r_blur.status_code == 201
    assert r_blur.get_json()["document"]["predicted_class"] == "UNREADABLE"
    assert r_blur.get_json()["message"] == USER_MESSAGES["UNREADABLE"]

    # 8) PII log temizleyici testi
    assert "[TC_MASKED]" in sanitize_log_text(f"Hata TC {tc} 0555 123 45 67")
    assert tc not in sanitize_log_text(f"Hata TC {tc}")


def test_rate_limiting_on_document_upload(client, doc_app_ctx):
    doc_app_ctx["app"].config["DOC_UPLOAD_RATE_LIMIT"] = 2
    reset_rate_limits(doc_app_ctx["app"])

    csrf_user = _login(client, "ayse.doc@example.com")
    app_id = client.post(
        "/api/documents/applications",
        json={"consent_accepted": True, "notice_read": True},
        headers={"X-CSRF-Token": csrf_user},
    ).get_json()["application"]["id"]

    # 2 yükleme denemesi (geçersiz dosya bile olsa rate limit sayılır), 3. istek 429 döner
    for _ in range(2):
        client.post(
            f"/api/documents/applications/{app_id}/upload",
            data={"slot": "disability_report", "file": (io.BytesIO(b"x"), "a.txt", "text/plain")},
            headers={"X-CSRF-Token": csrf_user},
            content_type="multipart/form-data",
        )
    r3 = client.post(
        f"/api/documents/applications/{app_id}/upload",
        data={"slot": "disability_report", "file": (io.BytesIO(b"x"), "b.txt", "text/plain")},
        headers={"X-CSRF-Token": csrf_user},
        content_type="multipart/form-data",
    )
    assert r3.status_code == 429
