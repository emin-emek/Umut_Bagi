import os
import click
from dotenv import load_dotenv
from flask import Flask, jsonify
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from sqlalchemy.schema import CreateTable
from werkzeug.exceptions import RequestEntityTooLarge

from app.proxy import TrustedProxyMiddleware, parse_trusted_proxies

# Çevre değişkenlerini yükle
load_dotenv()

# Küresel SQLAlchemy nesnesi
db = SQLAlchemy()

_WEAK_SECRET_KEYS = {
    "",
    "dev-secret-key-change-me",
    "change-me-to-a-secure-key",
    "secret",
    "dev",
    "changeme",
}


def _rebuild_sqlite_users():
    """SQLite sütun kuralını değiştiremez; users tablosu güncel tanımla yeniden kurulup kayıtlar aktarılır."""
    table = db.metadata.tables["users"]
    create_sql = str(CreateTable(table).compile(dialect=db.engine.dialect))
    old_columns = {col["name"] for col in inspect(db.engine).get_columns("users")}
    columns = ", ".join(col.name for col in table.columns if col.name in old_columns)
    with db.engine.connect() as connection:
        raw = connection.connection.driver_connection
        previous_level, raw.isolation_level = raw.isolation_level, None
        foreign_keys = raw.execute("PRAGMA foreign_keys").fetchone()[0]
        try:
            # Tablo silinirken bağlı ilanlar silinmesin diye yabancı anahtar denetimi geçici olarak kapanır
            raw.execute("PRAGMA foreign_keys=OFF")
            raw.execute("BEGIN IMMEDIATE")
            raw.execute(create_sql.replace("CREATE TABLE users", "CREATE TABLE users_new", 1))
            raw.execute(f"INSERT INTO users_new ({columns}) SELECT {columns} FROM users")
            raw.execute("DROP TABLE users")
            raw.execute("ALTER TABLE users_new RENAME TO users")
            raw.execute("COMMIT")
        except Exception:
            if raw.in_transaction:
                raw.execute("ROLLBACK")
            raise
        finally:
            raw.execute(f"PRAGMA foreign_keys={int(foreign_keys)}")
            raw.isolation_level = previous_level


def _update_user_rules(inspector):
    """E-postayı isteğe bağlı yapar; ilk sürümden kalan tabloda yönetici rolüne de izin verir."""
    email_required = next(col for col in inspector.get_columns("users") if col["name"] == "email")["nullable"] is False
    if db.engine.dialect.name == "sqlite":
        table_sql = db.session.execute(
            text("SELECT sql FROM sqlite_master WHERE type = 'table' AND name = 'users'")
        ).scalar() or ""
        db.session.commit()
        if email_required or ("check_user_role" in table_sql and "'admin'" not in table_sql):
            _rebuild_sqlite_users()
    elif email_required:
        db.session.execute(text("ALTER TABLE users ALTER COLUMN email DROP NOT NULL"))
        db.session.commit()


def ensure_schema_columns(app):
    """Mevcut veritabanında yeni eklenen sütunların varlığını kontrol eder ve eksikleri tamamlar."""
    with app.app_context():
        db.create_all()
        inspector = inspect(db.engine)
        # PostgreSQL'de DATETIME türü yoktur; lehçeye uygun tür adını kullan (SQLite: DATETIME, PG: TIMESTAMP)
        datetime_type = db.DateTime().compile(dialect=db.engine.dialect)
        if "users" in inspector.get_table_names():
            existing_user_cols = {col["name"] for col in inspector.get_columns("users")}
            if "password_hash" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN password_hash VARCHAR(255)"))
            if "totp_secret_encrypted" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN totp_secret_encrypted TEXT"))
            if "totp_confirmed_at" not in existing_user_cols:
                db.session.execute(text(f"ALTER TABLE users ADD COLUMN totp_confirmed_at {datetime_type}"))
            if "totp_last_step" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN totp_last_step INTEGER"))
            if "phone" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN phone VARCHAR(20)"))
            if "login_phone" not in existing_user_cols:
                # SQLite tekil sütun ekleyemez; orada kural aşağıdaki yeniden kurmayla gelir
                unique = "" if db.engine.dialect.name == "sqlite" else " UNIQUE"
                db.session.execute(text(f"ALTER TABLE users ADD COLUMN login_phone VARCHAR(20){unique}"))
            if "phone_verified_at" not in existing_user_cols:
                db.session.execute(text(f"ALTER TABLE users ADD COLUMN phone_verified_at {datetime_type}"))
            if "sms_enabled" not in existing_user_cols:
                default = "1" if db.engine.dialect.name == "sqlite" else "true"
                db.session.execute(text(f"ALTER TABLE users ADD COLUMN sms_enabled BOOLEAN NOT NULL DEFAULT {default}"))
            if "address" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN address TEXT"))
            if "identity_document_status" not in existing_user_cols:
                db.session.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN identity_document_status VARCHAR(32) "
                        "NOT NULL DEFAULT 'not_submitted'"
                    )
                )
            if "disability_report_status" not in existing_user_cols:
                db.session.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN disability_report_status VARCHAR(32) "
                        "NOT NULL DEFAULT 'not_submitted'"
                    )
                )
            if "document_classification_status" not in existing_user_cols:
                db.session.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN document_classification_status VARCHAR(32) "
                        "NOT NULL DEFAULT 'pending'"
                    )
                )
            if "document_consistency_status" not in existing_user_cols:
                db.session.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN document_consistency_status VARCHAR(32) "
                        "NOT NULL DEFAULT 'pending'"
                    )
                )
            if "verification_submitted_at" not in existing_user_cols:
                db.session.execute(text(f"ALTER TABLE users ADD COLUMN verification_submitted_at {datetime_type}"))
            if "verification_reviewed_at" not in existing_user_cols:
                db.session.execute(text(f"ALTER TABLE users ADD COLUMN verification_reviewed_at {datetime_type}"))
            if "verification_reviewer_id" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN verification_reviewer_id INTEGER"))
            if "donation_eligibility_status" not in existing_user_cols:
                db.session.execute(
                    text(
                        "ALTER TABLE users ADD COLUMN donation_eligibility_status VARCHAR(32) "
                        "NOT NULL DEFAULT 'not_eligible'"
                    )
                )
        if "listings" in inspector.get_table_names():
            existing_columns = {col["name"] for col in inspector.get_columns("listings")}
            if "approval_status" not in existing_columns:
                db.session.execute(
                    text(
                        "ALTER TABLE listings ADD COLUMN approval_status VARCHAR(50) "
                        "NOT NULL DEFAULT 'pending_verification'"
                    )
                )
            if "rejection_reason" not in existing_columns:
                db.session.execute(
                    text("ALTER TABLE listings ADD COLUMN rejection_reason VARCHAR(500)")
                )
            if "declined_donor_ids" not in existing_columns:
                db.session.execute(text("ALTER TABLE listings ADD COLUMN declined_donor_ids TEXT"))
            if "match_confirmed_at" not in existing_columns:
                db.session.execute(text(f"ALTER TABLE listings ADD COLUMN match_confirmed_at {datetime_type}"))
                # Eski eşleşmelerde iletişim bilgileri zaten paylaşılmıştı; onaylanmış sayılır
                db.session.execute(
                    text(
                        "UPDATE listings SET match_confirmed_at = CURRENT_TIMESTAMP "
                        "WHERE listing_type = 'need' AND status IN ('matched', 'closed')"
                    )
                )
            if "match_requested_at" not in existing_columns:
                db.session.execute(text(f"ALTER TABLE listings ADD COLUMN match_requested_at {datetime_type}"))
                # Bekleyen eski teklifler için süre güncelleme anından başlar
                db.session.execute(
                    text(
                        "UPDATE listings SET match_requested_at = CURRENT_TIMESTAMP "
                        "WHERE status = 'matched' AND match_confirmed_at IS NULL"
                    )
                )
            for column, sql_type in (
                ("cargo_company", "VARCHAR(60)"),
                ("cargo_code", "VARCHAR(64)"),
                ("cargo_code_at", datetime_type),
                ("fulfilled_by_id", "INTEGER REFERENCES listings (id) ON DELETE SET NULL"),
                ("dismissed_donation_ids", "TEXT"),
                ("max_weight_kg", "INTEGER"),
                ("offered_need_ids", "TEXT"),
                ("offered_at", datetime_type),
                ("device", "VARCHAR(40)"),
                ("specs", "TEXT"),
            ):
                if column not in existing_columns:
                    db.session.execute(text(f"ALTER TABLE listings ADD COLUMN {column} {sql_type}"))
            if "delivery_method" not in existing_columns:
                db.session.execute(
                    text("ALTER TABLE listings ADD COLUMN delivery_method VARCHAR(10) NOT NULL DEFAULT 'cargo'")
                )
            else:
                db.session.execute(text("UPDATE listings SET delivery_method = 'cargo' WHERE delivery_method = 'hand'"))
        if "verification_applications" in inspector.get_table_names():
            existing_columns = {col["name"] for col in inspector.get_columns("verification_applications")}
            if "verification_channel" not in existing_columns:
                db.session.execute(
                    text(
                        "ALTER TABLE verification_applications ADD COLUMN verification_channel VARCHAR(16) "
                        "NOT NULL DEFAULT 'upload'"
                    )
                )
            if "report_reference_encrypted" not in existing_columns:
                db.session.execute(
                    text("ALTER TABLE verification_applications ADD COLUMN report_reference_encrypted TEXT")
                )
        # Kabul adımı kalktı: bekleyen eski teklifler, adres gizli kalacağı için kargoyla eşleşmiş sayılır
        db.session.execute(
            text(
                "UPDATE listings SET match_confirmed_at = COALESCE(match_requested_at, CURRENT_TIMESTAMP), "
                "delivery_method = 'cargo' "
                "WHERE listing_type = 'need' AND status = 'matched' AND match_confirmed_at IS NULL"
            )
        )
        if "listing_id" not in {col["name"] for col in inspector.get_columns("notifications")}:
            db.session.execute(text(
                "ALTER TABLE notifications ADD COLUMN listing_id INTEGER REFERENCES listings (id) ON DELETE SET NULL"
            ))
        db.session.commit()
        if "users" in inspector.get_table_names():
            _update_user_rules(inspect(db.engine))
        # create_all var olan tablolara sonradan eklenen dizinleri oluşturmaz
        for table in db.metadata.sorted_tables:
            for index in table.indexes:
                index.create(bind=db.engine, checkfirst=True)
        from app.models.listing import Listing
        from app.services.device_specs import remove_measurements
        from app.services.shipping import codes_enabled, issue_missing_codes

        for need in Listing.query.filter(Listing.listing_type == "need", Listing.specs.isnot(None)):
            cleaned = remove_measurements(need.specs)
            if cleaned is not None:
                need.specs = cleaned
        db.session.commit()

        if codes_enabled():
            issue_missing_codes()


def create_app(test_config=None):
    """
    Application Factory Pattern kullanarak Flask uygulamasını oluşturur ve yapılandırır.
    """
    app = Flask(__name__)

    db_url = os.environ.get("DATABASE_URL", "sqlite:///umut_bagi.db")
    # Sürücü açıkça yazılır: SQLAlchemy 2.1 varsayılan olarak kurulu olmayan psycopg 3'ü arar
    for prefix in ("postgres://", "postgresql://"):
        if db_url.startswith(prefix):
            db_url = "postgresql+psycopg2://" + db_url[len(prefix):]

    flask_env = (os.environ.get("FLASK_ENV") or "").strip().lower()
    session_cookie_secure_env = os.environ.get("SESSION_COOKIE_SECURE")

    max_request_mb = int(os.environ.get("DOC_MAX_REQUEST_MB", "45"))
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-me"),
        SQLALCHEMY_DATABASE_URI=db_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        # Veritabanı yeniden başlarsa kopmuş bağlantı kullanılmadan önce yenilenir
        SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True},
        MAX_CONTENT_LENGTH=max_request_mb * 1024 * 1024,
        REPORT_ENCRYPTION_KEY=os.environ.get("REPORT_ENCRYPTION_KEY"),
        REPORT_RETENTION_DAYS=int(os.environ.get("REPORT_RETENTION_DAYS", "30")),
        DOC_MAX_IMAGE_BYTES=int(os.environ.get("DOC_MAX_IMAGE_MB", "10")) * 1024 * 1024,
        DOC_MAX_PDF_BYTES=int(os.environ.get("DOC_MAX_PDF_MB", "20")) * 1024 * 1024,
        DOC_MAX_PDF_PAGES=int(os.environ.get("DOC_MAX_PDF_PAGES", "10")),
        DOC_UPLOAD_RATE_LIMIT=int(os.environ.get("DOC_UPLOAD_RATE_LIMIT", "30")),
        DOC_UPLOAD_RATE_WINDOW_SECONDS=int(os.environ.get("DOC_UPLOAD_RATE_WINDOW_SECONDS", "300")),
        DOC_DAILY_USER_UPLOAD_LIMIT=int(os.environ.get("DOC_DAILY_USER_UPLOAD_LIMIT", "50")),
        DOC_CLASSIFIER_HIGH_THRESHOLD=float(os.environ.get("DOC_CLASSIFIER_HIGH_THRESHOLD", "0.90")),
        DOC_CLASSIFIER_MEDIUM_THRESHOLD=float(os.environ.get("DOC_CLASSIFIER_MEDIUM_THRESHOLD", "0.70")),
        TESSERACT_CMD=os.environ.get("TESSERACT_CMD") or "",
        TESSDATA_DIR=os.environ.get("TESSDATA_DIR") or "",
        # Deneme mağazası ve UB kargo kodları: gerçek ödeme almaz, gerçek ürün göndermez.
        # Gerçek kullanıcı alınmadan önce "false" yapılmalıdır.
        DEMO_SHOP_ENABLED=os.environ.get("DEMO_SHOP_ENABLED", "true").strip().lower() == "true",
        # Kargo firmasının paket durumunu bildirirken kullandığı imza anahtarı; boşsa bağlantı kapalıdır
        CARGO_WEBHOOK_SECRET=(os.environ.get("CARGO_WEBHOOK_SECRET") or "").strip(),
        # Deneme mağazasındaki ödemeyi Paycell'in test ortamından geçirir (gerçek para çekilmez)
        PAYCELL_TEST_ENABLED=os.environ.get("PAYCELL_TEST_ENABLED", "true").strip().lower() == "true",
        # Turkcell Mesaj Üssü; ilk üçü birlikte tanımlanınca SMS gerçekten gönderilir (docs/sms-bildirimleri.md)
        MESAJ_USSU_USERNAME=(os.environ.get("MESAJ_USSU_USERNAME") or "").strip(),
        MESAJ_USSU_PASSWORD=(os.environ.get("MESAJ_USSU_PASSWORD") or "").strip(),
        MESAJ_USSU_SENDER=(os.environ.get("MESAJ_USSU_SENDER") or "").strip(),
        MESAJ_USSU_URL=os.environ.get("MESAJ_USSU_URL")
        or "https://mesajussu.turkcell.com.tr/api/api/integration/v1",
        # Deneme: SMS gönderilmez, gidecek metin kişinin bildirim sayfasında gösterilir
        SMS_DEMO_ENABLED=os.environ.get("SMS_DEMO_ENABLED", "true").strip().lower() == "true",
        # Turkcell Hızlı Giriş; ilk dördü birlikte tanımlanınca gerçek servis kullanılır (docs/hizli-giris.md)
        HIZLI_GIRIS_CLIENT_ID=(os.environ.get("HIZLI_GIRIS_CLIENT_ID") or "").strip(),
        HIZLI_GIRIS_CLIENT_SECRET=(os.environ.get("HIZLI_GIRIS_CLIENT_SECRET") or "").strip(),
        HIZLI_GIRIS_USERINFO_URL=(os.environ.get("HIZLI_GIRIS_USERINFO_URL") or "").strip(),
        HIZLI_GIRIS_REDIRECT_URI=(os.environ.get("HIZLI_GIRIS_REDIRECT_URI") or "").strip(),
        HIZLI_GIRIS_AUTHORIZE_URL=os.environ.get("HIZLI_GIRIS_AUTHORIZE_URL")
        or "https://hizligiris.com.tr/hizligiris/oauth/authorize",
        HIZLI_GIRIS_TOKEN_URL=os.environ.get("HIZLI_GIRIS_TOKEN_URL")
        or "https://hizligiris.com.tr/hizligiris/oauth/token",
        # Gerçek servise bağlanmayan deneme; yalnızca demo girişi açık yerel ortamda çalışır
        HIZLI_GIRIS_DEMO_ENABLED=os.environ.get("HIZLI_GIRIS_DEMO_ENABLED", "true").strip().lower() == "true",
        ENABLE_DEMO_LOGIN=os.environ.get("ENABLE_DEMO_LOGIN", "false").lower() == "true",
        REPORT_STORAGE_DIR=os.environ.get("REPORT_STORAGE_DIR")
        or os.path.join(app.instance_path, "encrypted_reports"),
        CSRF_ENABLED=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,
        VOICE_LISTING_RATE_LIMIT=int(os.environ.get("VOICE_LISTING_RATE_LIMIT", "60")),
        VOICE_LISTING_RATE_WINDOW_SECONDS=int(os.environ.get("VOICE_LISTING_RATE_WINDOW_SECONDS", "300")),
        VOICE_REGISTER_RATE_LIMIT=int(os.environ.get("VOICE_REGISTER_RATE_LIMIT", "30")),
        VOICE_REGISTER_RATE_WINDOW_SECONDS=int(os.environ.get("VOICE_REGISTER_RATE_WINDOW_SECONDS", "60")),
        LOGIN_RATE_LIMIT=int(os.environ.get("LOGIN_RATE_LIMIT", "10")),
        LOGIN_RATE_WINDOW_SECONDS=int(os.environ.get("LOGIN_RATE_WINDOW_SECONDS", "900")),
        SESSION_MAX_HOURS=int(os.environ.get("SESSION_MAX_HOURS", "336")),
        ADMIN_SESSION_MAX_HOURS=int(os.environ.get("ADMIN_SESSION_MAX_HOURS", "8")),
        ADMIN_SESSION_IDLE_MINUTES=int(os.environ.get("ADMIN_SESSION_IDLE_MINUTES", "30")),
        DELIVERY_CONFIRM_HOURS=int(os.environ.get("DELIVERY_CONFIRM_HOURS", "72")),
        MAX_PENDING_OFFERS=int(os.environ.get("MAX_PENDING_OFFERS", "3")),
        MAX_ACTIVE_CLAIMS=int(os.environ.get("MAX_ACTIVE_CLAIMS", "3")),
        MATCH_OFFER_EXPIRE_HOURS=int(os.environ.get("MATCH_OFFER_EXPIRE_HOURS", "72")),
        SUGGESTION_HOLD_HOURS=int(os.environ.get("SUGGESTION_HOLD_HOURS", "24")),
        SUGGESTION_MAX_HOLDS=int(os.environ.get("SUGGESTION_MAX_HOLDS", "3")),
        REGISTER_RATE_LIMIT=int(os.environ.get("REGISTER_RATE_LIMIT", "10")),
        REGISTER_RATE_WINDOW_SECONDS=int(os.environ.get("REGISTER_RATE_WINDOW_SECONDS", "3600")),
        # Yalnızca yerel geliştirmede kapatılabilir; üretimde her zaman açıktır (aşağıda zorlanır)
        ADMIN_2FA_REQUIRED=os.environ.get("ADMIN_2FA_REQUIRED", "true").strip().lower() != "false",
        BACKUP_RETENTION_DAYS=int(os.environ.get("BACKUP_RETENTION_DAYS") or 0),
        DATA_CONTROLLER_NAME=os.environ.get("DATA_CONTROLLER_NAME") or "Umut Bağı",
        DATA_CONTROLLER_CONTACT=os.environ.get("DATA_CONTROLLER_CONTACT") or "info@umutbagi.org",
        DATA_HOSTING_NOTE=os.environ.get("DATA_HOSTING_NOTE") or "",
        ALLOWED_ORIGINS=os.environ.get("ALLOWED_ORIGINS", ""),
        # Canlıda platformun yük dengeleyicisi (iç ağ) ve Cloudflare güvenilen vekil sayılır
        TRUSTED_PROXIES=os.environ.get("TRUSTED_PROXIES")
        or ("private,cloudflare" if flask_env == "production" else "none"),
        EVREN_API_KEY=os.environ.get("EVREN_API_KEY"),
        EVREN_API_BASE_URL=os.environ.get("EVREN_API_BASE_URL", "https://evren-llmapi.ssyz.org.tr/v1"),
        EVREN_MODEL=os.environ.get("EVREN_MODEL", "auto"),
        EVREN_VISION_MODEL=os.environ.get("EVREN_VISION_MODEL") or "qwen3-vl-30b",
        COMPLAINT_RATE_LIMIT=int(os.environ.get("COMPLAINT_RATE_LIMIT", "20")),
        COMPLAINT_RATE_WINDOW_SECONDS=int(os.environ.get("COMPLAINT_RATE_WINDOW_SECONDS", "3600")),
        MESSAGE_RATE_LIMIT=int(os.environ.get("MESSAGE_RATE_LIMIT", "30")),
        MESSAGE_RATE_WINDOW_SECONDS=int(os.environ.get("MESSAGE_RATE_WINDOW_SECONDS", "300")),
        PHOTO_DRAFT_RATE_LIMIT=int(os.environ.get("PHOTO_DRAFT_RATE_LIMIT", "15")),
        PHOTO_DRAFT_RATE_WINDOW_SECONDS=int(os.environ.get("PHOTO_DRAFT_RATE_WINDOW_SECONDS", "3600")),
    )

    if test_config is not None:
        app.config.update(test_config)

    if 0 < len(app.config["CARGO_WEBHOOK_SECRET"]) < 32:
        raise RuntimeError("CARGO_WEBHOOK_SECRET en az 32 karakter olmalıdır.")

    from app.services import fast_login, sms

    for service, settings in (("Hızlı Giriş", fast_login.REAL_SETTINGS), ("Mesaj Üssü", sms.REAL_SETTINGS)):
        missing = [key for key in settings if not app.config[key]]
        if missing and len(missing) < len(settings):
            raise RuntimeError(f"{service} ayarı eksik: {', '.join(missing)}")

    is_testing = bool(app.config.get("TESTING", False))
    if flask_env == "production" and not is_testing:
        app.config["ADMIN_2FA_REQUIRED"] = True
    is_development = (flask_env == "development") or bool(app.config.get("DEBUG", False))

    if test_config is None or "SESSION_COOKIE_SECURE" not in test_config:
        if session_cookie_secure_env is not None and session_cookie_secure_env.strip() != "":
            app.config["SESSION_COOKIE_SECURE"] = (
                session_cookie_secure_env.strip().lower() in ("1", "true", "yes", "on")
            )
        else:
            app.config["SESSION_COOKIE_SECURE"] = (flask_env == "production") and not is_testing

    raw_secret = app.config.get("SECRET_KEY")
    secret_key = raw_secret.strip() if isinstance(raw_secret, str) else ""
    is_weak_secret = (secret_key in _WEAK_SECRET_KEYS) or (len(secret_key) < 16)
    if is_weak_secret and not is_testing:
        if not is_development:
            raise RuntimeError(
                "Üretim ortamında güçlü ve benzersiz bir SECRET_KEY tanımlanmalıdır."
            )
        app.logger.warning(
            "Geliştirme ortamında varsayılan veya zayıf SECRET_KEY kullanılıyor."
        )
        if not secret_key:
            app.config["SECRET_KEY"] = "dev-secret-key-change-me"

    # Arayüz API ile aynı kökenden sunulur; CORS yalnızca açıkça izin verilen kökenlere açılır (virgülle ayrılır)
    allowed_origins = [o.strip().rstrip("/") for o in app.config["ALLOWED_ORIGINS"].split(",") if o.strip()]
    if "*" in allowed_origins and flask_env == "production":
        app.logger.warning("Üretim ortamında ALLOWED_ORIGINS=* yok sayıldı; izinli alan adlarını açıkça yazın.")
        allowed_origins = [o for o in allowed_origins if o != "*"]
    if allowed_origins:
        CORS(app, resources={r"/api/*": {"origins": allowed_origins}})

    trusted_proxies = parse_trusted_proxies(app.config["TRUSTED_PROXIES"])
    if trusted_proxies:
        app.wsgi_app = TrustedProxyMiddleware(app.wsgi_app, trusted_proxies)

    db.init_app(app)

    from app.errors import init_errors
    from app.security import init_csrf, init_security_headers
    from app.routes import api_bp
    from app.routes.fast_login import fast_login_bp
    from app.routes.shipments import shipment_pages_bp
    from app.routes.pages import pages_bp

    # CSRF denetiminin ve hata sayfalarının yanıtları da güvenlik başlıklarını alır
    init_security_headers(app)
    init_csrf(app)
    init_errors(app)

    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(pages_bp)
    app.register_blueprint(shipment_pages_bp)
    app.register_blueprint(fast_login_bp)

    @app.errorhandler(413)
    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(error):
        detail = getattr(error, "description", None)
        if detail and isinstance(detail, str) and "body" not in detail.lower() and "capacity" not in detail.lower():
            return jsonify({"error": detail}), 413
        return jsonify({"error": "Yüklenen dosya boyutu izin verilen üst sınırı aşıyor."}), 413

    @app.cli.command("purge-expired-reports")
    def purge_expired_reports_command():
        """Saklama süresi dolan rapor verilerini siler ve süresi geçen onayları kaldırır."""
        from app.services.report_service import purge_expired_reports

        purged_ids = purge_expired_reports()
        print(f">>> [Cron] {len(purged_ids)} adet süresi dolmuş rapor temizlendi.")

    @app.cli.command("send-sms")
    @click.option("--watch", is_flag=True, help="Kapatılana kadar dakikada bir gönderir.")
    def send_sms_command(watch):
        """Bekleyen SMS bildirimlerini gönderir; Mesaj Üssü ayarlı değilse hemen biter."""
        import time

        from app.services.notifications import send_pending_sms

        if sms.mode() != "real":
            click.echo("Mesaj Üssü ayarlı değil, SMS gönderilmiyor.")
            return
        while True:
            try:
                sent = send_pending_sms()
                if sent or not watch:
                    click.echo(f"{sent} SMS gönderildi.")
            except Exception:
                if not watch:
                    raise
                db.session.rollback()
                app.logger.exception("SMS gönderimi yarıda kaldı, bir dakika sonra yeniden denenecek")
            if not watch:
                return
            db.session.remove()
            time.sleep(60)

    @app.cli.command("clean-listing-images")
    def clean_listing_images_command():
        """Önceden yüklenmiş ilan görsellerindeki konum bilgisini ve kişisel dosya adlarını temizler."""
        from app.routes.main import clean_existing_listing_images

        cleaned, removed = clean_existing_listing_images()
        click.echo(f"{cleaned} görsel temizlendi, okunamayan {removed} görsel kaldırıldı.")

    @app.cli.command("test-photo")
    @click.argument("paths", nargs=-1, required=True, type=click.Path(exists=True, dir_okay=False))
    def test_photo_command(paths):
        """EVREN anahtarını ve fotoğraf tanımayı bilgisayardaki fotoğraflarla dener; hiçbir şey kaydetmez."""
        from app.services.listing_images import sanitize_image
        from app.services.photo_assistant import PhotoServiceError, draft_from_photo

        if not app.config["EVREN_API_KEY"]:
            raise click.ClickException(".env dosyasında EVREN_API_KEY boş.")
        for path in paths:
            click.echo(f"\n{os.path.basename(path)}")
            try:
                with open(path, "rb") as handle:
                    image_bytes, _ = sanitize_image(handle.read())
                draft = draft_from_photo(image_bytes, app.config["EVREN_API_KEY"], app.config["EVREN_VISION_MODEL"],
                                         app.config["EVREN_API_BASE_URL"])
            except (PhotoServiceError, ValueError) as exc:
                click.echo(f"  HATA: {exc}")
                continue
            click.echo(f"  Ürün: {draft['title'] or 'tanınmadı'} (emin: {'evet' if draft['certain'] else 'hayır'})")
            click.echo(f"  Durum: {draft['description'] or '-'}")
            click.echo(f"  Bağışçıya sorulacak: {' '.join(draft['questions']) or '-'}")
            click.echo(f"  Kişi görünüyor: {'evet' if draft['person_visible'] else 'hayır'}")

    @app.cli.command("test-report")
    @click.argument("path", type=click.Path(exists=True, dir_okay=False))
    @click.option("--name", prompt="Hesaptaki ad soyad")
    def test_report_command(path, name):
        """Raporun nasıl okunduğunu bilgisayarda dener; hiçbir şey kaydetmez, ad ve numarayı ekrana yazmaz."""
        from app.services.documents.consistency import check_report_against_account
        from app.services.documents.ocr_engine import get_default_ocr_engine
        from app.services.documents.pipeline import analyze_document_bytes

        engine = get_default_ocr_engine()
        with open(path, "rb") as handle:
            raw = handle.read()
        try:
            analysis = analyze_document_bytes(raw, raw.startswith(b"%PDF"), "disability_report", account_name=name)
        except (RuntimeError, ValueError) as exc:
            raise click.ClickException(str(exc))
        fields = analysis.extracted_fields.get("fields") or {}
        read_name = (fields.get("full_name") or {}).get("value")
        result = check_report_against_account({
            "predicted_class": analysis.classification.predicted_class,
            "confidence_tier": analysis.classification.confidence_tier,
            "extracted": analysis.extracted_fields,
        }, name)
        yes_no = lambda value: "evet" if value else "hayır"
        click.echo(f"Belge türü: {analysis.classification.predicted_class}")
        click.echo(f"Yazının kaynağı: {'PDF içindeki metin' if analysis.ocr.used_embedded_text else 'görüntüden okuma'}")
        click.echo(f"Okuma güveni: %{analysis.ocr.avg_confidence * 100:.0f}, kelime: {len(analysis.ocr.words)}")
        click.echo(f"Tesseract kurulu: {yes_no(engine.is_available())}, Türkçe verisi: {yes_no(engine.has_turkish_data())}")
        masked = " ".join(word[0] + "*" * (len(word) - 1) for word in (read_name or "").split())
        click.echo(f"'Adı Soyadı' yanından okunan: {masked or 'okunamadı'}")
        click.echo(f"Hesaptaki ad raporda bulundu: {yes_no(analysis.extracted_fields.get('account_name_in_text'))}")
        click.echo(f"T.C. kimlik no bulundu: {yes_no((fields.get('tc_no') or {}).get('value'))}")
        click.echo(f"Sonuç: {result.status} ({', '.join(result.reasons)})")

    @app.cli.command("create-admin")
    @click.option("--email", prompt="E-posta")
    @click.option("--name", prompt="Ad Soyad")
    @click.password_option("--password", prompt="Parola", confirmation_prompt="Parola (tekrar)")
    def create_admin_command(email, name, password):
        """Yönetici hesabı oluşturur (açık kayıt yönetici rolüne kapalıdır)."""
        from app.models.user import User

        email = email.strip().lower()
        if len(password) < 8 or not password.strip():
            raise click.ClickException("Parola en az 8 karakter olmalıdır.")
        if User.query.filter_by(email=email).first():
            raise click.ClickException("Bu e-posta adresi zaten kullanımda.")
        admin = User(name=name.strip(), email=email, role="admin", is_verified=True)
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()
        click.echo("Yönetici hesabı oluşturuldu. İlk girişte iki adımlı doğrulama kurulumu istenecek.")

    @app.cli.command("reset-admin-2fa")
    @click.option("--email", prompt="E-posta")
    def reset_admin_2fa_command(email):
        """Telefonunu kaybeden yöneticinin iki adımlı doğrulamasını sıfırlar; sonraki girişte yeniden kurulur."""
        from app.models.user import User
        from app.models.user_session import UserSession
        from app.services.report_service import record_audit_log

        admin = User.query.filter_by(email=email.strip().lower(), role="admin").first()
        if admin is None:
            raise click.ClickException("Bu e-postayla bir yönetici hesabı yok.")
        admin.totp_secret_encrypted = None
        admin.totp_confirmed_at = None
        admin.totp_last_step = None
        # Kaybolan cihazda açık kalmış oturumlar da kapanır
        UserSession.query.filter_by(user_id=admin.id).delete(synchronize_session=False)
        record_audit_log(actor_user_id=None, actor_role="system", action="admin_2fa_reset",
                         details=f"Yönetici #{admin.id} için iki adımlı doğrulama sıfırlandı.")
        db.session.commit()
        click.echo("Sıfırlandı. Yönetici sonraki girişinde yeniden kuracak.")

    return app
