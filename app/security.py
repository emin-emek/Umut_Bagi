import functools
import secrets
from flask import current_app, g, jsonify, redirect, request, session, url_for
from app import db
from app.models.user import User


def get_current_user():
    """Oturumdaki doğrulanmış kullanıcıyı sunucu tarafından döndürür."""
    user_id = session.get("user_id")
    if not user_id:
        return None

    user = db.session.get(User, user_id)
    if user is None:
        session.clear()
        return None
    return user


def login_user_session(user):
    """Kullanıcı oturumunu başlatır ve CSRF belirtecini yeniler."""
    session.clear()
    session["user_id"] = user.id
    session["user_role"] = user.role
    session["csrf_token"] = secrets.token_urlsafe(32)


def logout_user_session():
    """Mevcut kullanıcı oturumunu sonlandırır."""
    session.clear()


def get_csrf_token():
    """Oturuma bağlı CSRF belirtecini döndürür, yoksa üretir."""
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def _wants_json_response():
    return (
        request.path.startswith("/api/")
        or request.is_json
        or request.accept_mimetypes.best == "application/json"
    )


def login_required(fn):
    """Kimlik doğrulaması gerektiren uç noktaları korur."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if user is None:
            if _wants_json_response():
                return jsonify({"error": "Bu işlem için giriş yapmanız gerekmektedir."}), 401
            return redirect(url_for("pages.auth_view"))
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


def admin_required(fn):
    """Yalnızca 'admin' rolündeki kullanıcıların erişimine izin verir."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if user is None:
            if _wants_json_response():
                return jsonify({"error": "Bu işlem için giriş yapmanız gerekmektedir."}), 401
            return redirect(url_for("pages.auth_view"))
        if user.role != "admin":
            return jsonify({"error": "Bu işlem için yönetici yetkisi gereklidir."}), 403
        g.current_user = user
        return fn(*args, **kwargs)

    return wrapper


def init_csrf(app):
    """Tüm yazma istekleri (POST/PUT/PATCH/DELETE) için CSRF korumasını etkinleştirir."""

    @app.context_processor
    def inject_security_context():
        return {
            "csrf_token": get_csrf_token(),
            "enable_demo_login": bool(current_app.config.get("ENABLE_DEMO_LOGIN", False)),
        }

    @app.before_request
    def validate_csrf_token():
        if not current_app.config.get("CSRF_ENABLED", True):
            return None

        if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
            return None

        session_token = session.get("csrf_token")
        request_token = request.headers.get("X-CSRF-Token")

        if not request_token:
            request_token = request.form.get("csrf_token")

        if not request_token and request.is_json:
            payload = request.get_json(silent=True)
            if isinstance(payload, dict):
                request_token = payload.get("csrf_token")

        if (
            not session_token
            or not request_token
            or not isinstance(request_token, str)
            or not secrets.compare_digest(session_token, request_token)
        ):
            return jsonify({"error": "Geçersiz veya eksik CSRF doğrulama belirteci."}), 403
        return None
