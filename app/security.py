from collections import deque
from datetime import timedelta
import functools
import hashlib
import ipaddress
import secrets
import threading
import time
import weakref
from urllib.parse import urlsplit

from flask import current_app, g, has_app_context, jsonify, redirect, request, session, url_for
from app import db
from app.errors import error_response, wants_json_response
from app.models.report import utc_now
from app.models.user import User
from app.models.user_session import UserSession

_RATE_LIMIT_LOCK = threading.Lock()
_TRACKED_APPS = weakref.WeakSet()
# Bu sayıdan fazla anahtar birikince süresi dolanlar temizlenir (en sık dakikada bir)
_PRUNE_KEY_THRESHOLD = 5000
_PRUNE_INTERVAL_SECONDS = 60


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


def _prune_expired_keys(app, bucket, bucket_store, now, cutoff):
    """Süresi dolmuş anahtarları silerek belleğin sınırsız büyümesini önler."""
    if len(bucket_store) < _PRUNE_KEY_THRESHOLD:
        return
    pruned_at = app.extensions.setdefault("rate_limit_pruned_at", {})
    if now - pruned_at.get(bucket, float("-inf")) < _PRUNE_INTERVAL_SECONDS:
        return
    pruned_at[bucket] = now
    for key in [k for k, stamps in bucket_store.items() if not stamps or stamps[-1] <= cutoff]:
        del bucket_store[key]


def _check_and_record_rate_limit(app, bucket, limits, window_seconds):
    """`limits` ({anahtar: üst sınır}) içindeki tüm anahtarları tek kilit altında denetler ve kaydeder."""
    now = time.monotonic()
    cutoff = now - window_seconds

    with _RATE_LIMIT_LOCK:
        store = _get_rate_limit_store(app)
        bucket_store = store.setdefault(bucket, {})
        _prune_expired_keys(app, bucket, bucket_store, now, cutoff)

        for key, limit in limits.items():
            timestamps = bucket_store.setdefault(key, deque())
            while timestamps and timestamps[0] <= cutoff:
                timestamps.popleft()
            if len(timestamps) >= limit:
                retry_after = max(1, int(window_seconds - (now - timestamps[0])) + 1)
                return False, retry_after

        for key in limits:
            bucket_store[key].append(now)

    return True, 0


def _too_many_requests(message, retry_after):
    response = error_response(429, message)
    response.headers["Retry-After"] = str(retry_after)
    return response


def _client_network():
    """Hız sınırı için istemci adresi; IPv6'da tek abone tüm /64 ağı kullanabildiğinden ağ adresi esas alınır."""
    try:
        ip = ipaddress.ip_address(request.remote_addr or "")
    except ValueError:
        return request.remote_addr or "unknown"
    return str(ipaddress.ip_network((ip, 64), strict=False)) if ip.version == 6 else str(ip)


def _reserve(bucket, limits, window_seconds, message):
    """Denemeyi kaydeder; sınır aşıldıysa '{minutes}' alanı doldurulmuş 429 yanıtı, aksi halde None döndürür."""
    allowed, retry_after = _check_and_record_rate_limit(
        current_app._get_current_object(), bucket, limits, window_seconds
    )
    if allowed:
        return None
    return _too_many_requests(message.format(minutes=-(-retry_after // 60)), retry_after)


def _login_limits(email):
    limit = max(1, int(current_app.config.get("LOGIN_RATE_LIMIT", 10)))
    ip = _client_network()
    account = hashlib.sha256(email.encode("utf-8", "surrogatepass")).hexdigest()
    return {
        f"ip-account:{ip}:{account}": limit,
        # Tek IP'den çok hesap ve çok IP'den tek hesap denemelerine karşı daha geniş sınırlar
        f"ip:{ip}": limit * 5,
        f"account:{account}": limit * 5,
    }


def reserve_login_attempt(email):
    """
    Parola denetiminden önce bir giriş denemesi kaydeder; sınır aşıldıysa 429 yanıtı, aksi halde None döndürür.
    Deneme önceden kaydedildiği için eşzamanlı istekler sınırı aşamaz.
    """
    window_seconds = max(1, int(current_app.config.get("LOGIN_RATE_WINDOW_SECONDS", 900)))
    return _reserve(
        "login",
        _login_limits(email),
        window_seconds,
        "Çok fazla hatalı giriş denemesi yapıldı. Lütfen yaklaşık {minutes} dakika sonra tekrar deneyin.",
    )


def release_login_attempt(email):
    """Başarılı girişten sonra denemeyi geri alır; yalnızca hatalı denemeler sınıra sayılır."""
    with _RATE_LIMIT_LOCK:
        bucket_store = _get_rate_limit_store(current_app._get_current_object()).get("login", {})
        for key in _login_limits(email):
            if key.startswith("ip-account:"):
                bucket_store.pop(key, None)
            elif bucket_store.get(key):
                bucket_store[key].pop()


def reserve_registration(new_account=False):
    """
    Kayıt sınırını aynı ağ (IP) için uygular; sınır aşıldıysa 429 yanıtı, aksi halde None döndürür.
    `new_account=True` açılacak hesabı, aksi halde yalnızca denemeyi (5 kat geniş sınır) sayar; ikincisi
    kayıtlı e-postaların toplu taranmasını da yavaşlatır.
    """
    limit = max(1, int(current_app.config.get("REGISTER_RATE_LIMIT", 10)))
    window_seconds = max(1, int(current_app.config.get("REGISTER_RATE_WINDOW_SECONDS", 3600)))
    return _reserve(
        "register_account" if new_account else "register_attempt",
        {f"ip:{_client_network()}": limit if new_account else limit * 5},
        window_seconds,
        "Bu ağdan çok fazla kayıt işlemi yapıldı. Lütfen yaklaşık {minutes} dakika sonra tekrar deneyin.",
    )


def begin_two_factor(user):
    """Parolası doğrulanmış yöneticiyi, kod girilene kadar oturum açmadan bekletir."""
    _revoke_current_session()
    session.clear()
    session["pending_2fa"] = {"user_id": user.id, "at": int(time.time())}
    session["csrf_token"] = secrets.token_urlsafe(32)


def pending_two_factor_user():
    """Kod bekleyen yöneticiyi döndürür; bekleme 10 dakika sonra geçersizleşir."""
    pending = session.get("pending_2fa")
    if not isinstance(pending, dict) or time.time() - pending.get("at", 0) > 600:
        session.pop("pending_2fa", None)
        return None
    user = db.session.get(User, pending.get("user_id"))
    return user if user is not None and user.role == "admin" else None


def reserve_two_factor_attempt(user_id):
    """Kod tahminini sınırlar: hesap başına 15 dakikada 5 deneme."""
    return _reserve(
        "two_factor",
        {f"user:{user_id}": 5},
        900,
        "Çok fazla hatalı kod girildi. Lütfen yaklaşık {minutes} dakika sonra tekrar deneyin.",
    )


def reset_rate_limits_for_two_factor(user_id):
    with _RATE_LIMIT_LOCK:
        store = _get_rate_limit_store(current_app._get_current_object())
        store.get("two_factor", {}).pop(f"user:{user_id}", None)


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

            keys = [f"ip:{_client_network()}"]
            user_id = session.get("user_id")
            if user_id:
                keys.append(f"user:{user_id}")
            sess_token = session.get("csrf_token")
            if sess_token:
                keys.append(f"session:{sess_token}")

            allowed, retry_after = _check_and_record_rate_limit(
                current_app._get_current_object(),
                bucket=bucket,
                limits=dict.fromkeys(keys, limit),
                window_seconds=window_seconds,
            )
            if not allowed:
                return _too_many_requests(
                    "Çok fazla istek gönderdiniz. Lütfen biraz bekleyip tekrar deneyin.", retry_after
                )
            return fn(*args, **kwargs)

        return wrapper

    return decorator


def get_json_dict():
    """İstek gövdesindeki JSON nesnesini döndürür; nesne olmayan (liste, sayı vb.) gövdeleri boş sayar."""
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def clean_text(value):
    """İstemciden gelen metin/sayı değerini kırpılmış metne çevirir; diğer türleri boş metin sayar."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ""
    return str(value).strip()


def _hash_session_token(token):
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def create_user_session(user_id):
    """Veritabanında oturum açar ve çereze yazılacak belirteci döndürür."""
    token = secrets.token_urlsafe(32)
    db.session.add(UserSession(token_hash=_hash_session_token(token), user_id=user_id))
    db.session.commit()
    return token


def _revoke_current_session():
    token = session.get("sid")
    if isinstance(token, str):
        UserSession.query.filter_by(token_hash=_hash_session_token(token)).delete(synchronize_session=False)
        db.session.commit()


def _session_is_expired(record, user, now):
    config = current_app.config
    if user.role != "admin":
        return now - record.created_at > timedelta(hours=config["SESSION_MAX_HOURS"])
    return (
        now - record.created_at > timedelta(hours=config["ADMIN_SESSION_MAX_HOURS"])
        or now - record.last_seen_at > timedelta(minutes=config["ADMIN_SESSION_IDLE_MINUTES"])
    )


def purge_expired_sessions(now=None):
    """En uzun oturum süresini aşmış satırları siler (commit çağıran işleme aittir)."""
    config = current_app.config
    max_hours = max(config["SESSION_MAX_HOURS"], config["ADMIN_SESSION_MAX_HOURS"])
    return UserSession.query.filter(
        UserSession.created_at <= (now or utc_now()) - timedelta(hours=max_hours)
    ).delete(synchronize_session=False)


def get_current_user():
    """Çerezdeki belirteci sunucudaki oturumla eşleştirip kullanıcıyı döndürür; iptal edilmişse None."""
    token = session.get("sid")
    user_id = session.get("user_id")
    if not user_id:
        return None
    record = (
        UserSession.query.filter_by(token_hash=_hash_session_token(token), user_id=user_id).first()
        if isinstance(token, str)
        else None
    )
    if record is None:
        # Çerez silinmez: hesap değiştirirken geç kalan eski bir istek, yeni açılan oturumun çerezini silebilir
        return None
    user = db.session.get(User, user_id)
    now = utc_now()
    if user is None or _session_is_expired(record, user, now):
        _revoke_current_session()
        session.clear()
        return None

    # Her istekte yazmamak için son görülme en sık dakikada bir güncellenir
    if now - record.last_seen_at > timedelta(minutes=1):
        # Sorguyla güncellenir: aynı anda çıkış yapılıp satır silindiyse hata vermez
        UserSession.query.filter_by(id=record.id).update({"last_seen_at": now}, synchronize_session=False)
        db.session.commit()
    return user


def login_user_session(user):
    """Kullanıcı oturumunu başlatır ve CSRF belirtecini yeniler."""
    _revoke_current_session()
    session.clear()
    session["sid"] = create_user_session(user.id)
    session["user_id"] = user.id
    session["user_role"] = user.role
    session["csrf_token"] = secrets.token_urlsafe(32)


def logout_user_session():
    """Mevcut oturumu sunucuda da iptal eder; çerezin kopyası artık çalışmaz."""
    _revoke_current_session()
    session.clear()


def get_csrf_token():
    """Oturuma bağlı CSRF belirtecini döndürür, yoksa üretir."""
    token = session.get("csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["csrf_token"] = token
    return token


def login_required(fn):
    """Kimlik doğrulaması gerektiren uç noktaları korur."""
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        user = get_current_user()
        if user is None:
            if wants_json_response():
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
            if wants_json_response():
                return jsonify({"error": "Bu işlem için giriş yapmanız gerekmektedir."}), 401
            return redirect(url_for("pages.auth_view"))
        if user.role != "admin":
            if wants_json_response():
                return jsonify({"error": "Bu işlem için yönetici yetkisi gereklidir."}), 403
            return error_response(403, "Bu sayfa yalnızca yöneticilere açıktır.")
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

        # Kargo firmasının sunucusu çerez kullanmaz; isteği imzasıyla doğrulanır (routes/carrier.py)
        if request.endpoint == "api.carrier.carrier_event":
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
            if wants_json_response():
                return jsonify({"error": "Geçersiz veya eksik CSRF doğrulama belirteci."}), 403
            return error_response(
                403, "Güvenliğiniz için işlem yapılmadı. Önceki sayfaya dönüp yenileyin ve yeniden deneyin.",
                "Sayfanın süresi dolmuş",
            )
        return None


def _content_security_policy(app):
    """
    Sayfanın yalnızca bu sitenin dosyalarını yüklemesine izin verir. Şablonlardaki onclick="" düğmeleri yüzünden
    satır içi koda izin verilir; bu yüzden kullanıcı metinlerinin kaçışlanması (escapeHtml) hâlâ zorunludur.
    """
    from app.services import fast_login

    form_targets = "'self'"
    if fast_login.mode() == "real":
        # Tarayıcı bu kuralı formun yönlendirdiği adrese de uygular
        target = urlsplit(app.config["HIZLI_GIRIS_AUTHORIZE_URL"])
        form_targets += f" {target.scheme}://{target.netloc}"
    return "; ".join((
        "default-src 'self'",
        "script-src 'self' 'unsafe-inline'",
        "style-src 'self' 'unsafe-inline'",
        "img-src 'self' data: https:",
        "object-src 'none'",
        "base-uri 'none'",
        f"form-action {form_targets}",
        "frame-ancestors 'none'",
    ))


def init_security_headers(app):
    """Tarayıcının güvenlik önlemlerini açar: başka sitede gömülme, yabancı kod ve adresin dışarı sızması engellenir."""

    @app.after_request
    def add_security_headers(response):
        headers = response.headers
        headers.setdefault("X-Content-Type-Options", "nosniff")
        headers.setdefault("X-Frame-Options", "DENY")
        # Paket kodu gibi bilgiler adreste yer alır; başka siteye giden bağlantıda gönderilmez
        headers.setdefault("Referrer-Policy", "same-origin")
        headers.setdefault("Permissions-Policy", "camera=(), geolocation=(), payment=(), usb=(), microphone=(self)")
        if response.mimetype == "text/html":
            # Belgelerde (PDF) kullanılmaz; bazı tarayıcıların PDF görüntüleyicisini bozar
            headers.setdefault("Content-Security-Policy", _content_security_policy(current_app))
        if request.is_secure:
            headers.setdefault("Strict-Transport-Security", "max-age=31536000")
        return response
