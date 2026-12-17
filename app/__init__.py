import os
from dotenv import load_dotenv
from flask import Flask, jsonify
from flask_cors import CORS
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import inspect, text
from werkzeug.exceptions import RequestEntityTooLarge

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


def ensure_schema_columns(app):
    """Mevcut veritabanında yeni eklenen sütunların varlığını kontrol eder ve eksikleri tamamlar."""
    with app.app_context():
        db.create_all()
        inspector = inspect(db.engine)
        if "users" in inspector.get_table_names():
            existing_user_cols = {col["name"] for col in inspector.get_columns("users")}
            if "password_hash" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN password_hash VARCHAR(255)"))
            if "phone" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN phone VARCHAR(20)"))
            if "address" not in existing_user_cols:
                db.session.execute(text("ALTER TABLE users ADD COLUMN address TEXT"))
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
        db.session.commit()


def create_app(test_config=None):
    """
    Application Factory Pattern kullanarak Flask uygulamasını oluşturur ve yapılandırır.
    """
    app = Flask(__name__)

    db_url = os.environ.get("DATABASE_URL", "sqlite:///umut_bagi.db")
    if db_url.startswith("postgres://"):
        db_url = db_url.replace("postgres://", "postgresql://", 1)

    flask_env = (os.environ.get("FLASK_ENV") or "").strip().lower()
    session_cookie_secure_env = os.environ.get("SESSION_COOKIE_SECURE")

    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-secret-key-change-me"),
        SQLALCHEMY_DATABASE_URI=db_url,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        MAX_CONTENT_LENGTH=5 * 1024 * 1024,
        REPORT_ENCRYPTION_KEY=os.environ.get("REPORT_ENCRYPTION_KEY"),
        REPORT_RETENTION_DAYS=int(os.environ.get("REPORT_RETENTION_DAYS", "30")),
        ENABLE_DEMO_LOGIN=os.environ.get("ENABLE_DEMO_LOGIN", "false").lower() == "true",
        REPORT_STORAGE_DIR=os.environ.get("REPORT_STORAGE_DIR")
        or os.path.join(app.instance_path, "encrypted_reports"),
        CSRF_ENABLED=True,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=False,
        VOICE_REGISTER_RATE_LIMIT=int(os.environ.get("VOICE_REGISTER_RATE_LIMIT", "20")),
        VOICE_REGISTER_RATE_WINDOW_SECONDS=int(os.environ.get("VOICE_REGISTER_RATE_WINDOW_SECONDS", "60")),
        EVREN_API_KEY=os.environ.get("EVREN_API_KEY"),
        EVREN_API_BASE_URL=os.environ.get("EVREN_API_BASE_URL", "https://evren-llmapi.ssyz.org.tr/v1"),
        EVREN_MODEL=os.environ.get("EVREN_MODEL", "evren-llm-7b"),
    )

    if test_config is not None:
        app.config.update(test_config)

    is_testing = bool(app.config.get("TESTING", False))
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

    CORS(app, resources={r"/api/*": {"origins": os.environ.get("ALLOWED_ORIGINS", "*")}})

    db.init_app(app)

    from app.security import init_csrf
    from app.routes import api_bp
    from app.routes.pages import pages_bp

    init_csrf(app)

    app.register_blueprint(api_bp, url_prefix="/api")
    app.register_blueprint(pages_bp)

    @app.errorhandler(413)
    @app.errorhandler(RequestEntityTooLarge)
    def handle_file_too_large(_error):
        return jsonify({"error": "Dosya boyutu en fazla 5 MB olabilir."}), 413

    @app.cli.command("purge-expired-reports")
    def purge_expired_reports_command():
        """Saklama süresi dolan şifreli rapor dosyalarını siler."""
        from app.services.report_service import purge_expired_reports

        purged_ids = purge_expired_reports()
        print(f">>> [Cron] {len(purged_ids)} adet süresi dolmuş rapor temizlendi.")

    return app
