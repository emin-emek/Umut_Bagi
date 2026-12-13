from collections import deque
import functools
import secrets
import threading
import time
import weakref

from flask import current_app, g, has_app_context, jsonify, make_response, redirect, request, session, url_for
from markupsafe import escape
from app import db
from app.models.user import User

_RATE_LIMIT_LOCK = threading.Lock()
_TRACKED_APPS = weakref.WeakSet()


def _get_rate_limit_store(app):
    store = app.extensions.get("rate_limit_buckets")
    if store is None:
        store = {}
        app.extensions["rate_limit_buckets"] = store
        _TRACKED_APPS.add(app)
    return store


def reset_rate_limits(app=None, bucket=None):
    """Testlerde veya bakımda bellek içi hız sınırı pencerelerini sıfırlar."""
    with _RATE_LIMIT_LOCK:
        targets = []
        if app is not None:
            targets.append(app)
        else:
            targets.extend(list(_TRACKED_APPS))
            if has_app_context():
                active_app = current_app._get_current_object()
                if active_app not in targets:
                    targets.append(active_app)

        for target_app in targets:
            store = target_app.extensions.get("rate_limit_buckets")
            if not store:
                continue
            if bucket is None:
                store.clear()
            else:
                store.pop(bucket, None)


def _check_and_record_rate_limit(app, bucket, keys, limit, window_seconds):
    now = time.monotonic()
    cutoff = now - window_seconds

    with _RATE_LIMIT_LOCK:
        store = _get_rate_limit_store(app)
        bucket_store = store.setdefault(bucket, {})

        for key in keys:
            timestamps = bucket_store.setdefault(key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= limit:
                retry_after = max(1, int(window_seconds - (now - timestamps[0])) + 1)
                return False, retry_after

        for key in keys:
            bucket_store[key].append(now)

    return True, 0


def session_required(fn):
    """Geçerli bir sunucu oturumu (csrf_token) olmayan istekleri reddeder."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not session.get("csrf_token"):
            return jsonify({"error": "Bu işlem için geçerli bir oturum gereklidir."}), 401
        return fn(*args, **kwargs)

    return wrapper


def rate_limit(bucket, limit_config_key, window_config_key, default_limit=20, default_window=60):
    """Bellek içi kayan pencere tabanlı hız sınırı (rate limiting) uygular."""
    def decorator(fn):
        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            limit = max(1, int(current_app.config.get(limit_config_key, default_limit)))
            window_seconds = max(1, int(current_app.config.get(window_config_key, default_window)))

            keys = [f"ip:{request.remote_addr or 'unknown'}"]
            sess_token = session.get("csrf_token")
            if sess_token:
                keys.append(f"session:{sess_token}")

            allowed, retry_after = _check_and_record_rate_limit(
                current_app._get_current_object(),
                bucket=bucket,
                keys=keys,
                limit=limit,
                window_seconds=window_seconds,
            )
            if not allowed:
                return make_response(
                    jsonify(
                        {
                            "error": "Çok fazla istek gönderdiniz. Lütfen biraz bekleyip tekrar deneyin."
                        }
                    ),
                    429,
                    {"Retry-After": str(retry_after)},
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator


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
            if _wants_json_response():
                return jsonify({"error": "Bu işlem için yönetici yetkisi gereklidir."}), 403
            home_url = escape(url_for("pages.index"))
            return make_response(
                (
                    "<!doctype html>"
                    "<html lang=\"tr\">"
                    "<head><meta charset=\"utf-8\"><title>403 - Erişim Reddedildi</title></head>"
                    "<body>"
                    "<main style=\"font-family:system-ui,sans-serif;max-width:520px;margin:4rem auto;padding:2rem;\">"
                    "<h1>403 - Erişim Reddedildi</h1>"
                    "<p>Bu sayfayı görüntülemek için yönetici yetkisi gereklidir.</p>"
                    f"<p><a href=\"{home_url}\">Ana sayfaya dön</a></p>"
                    "</main>"
                    "</body>"
                    "</html>"
                ),
                403,
                {"Content-Type": "text/html; charset=utf-8"},
            )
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
