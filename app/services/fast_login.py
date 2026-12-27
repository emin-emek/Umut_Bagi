"""
Turkcell Hızlı Giriş (OpenID Connect) ile telefon numarası doğrulama. Ayrıntı: docs/hizli-giris.md

Kullanıcıdan yalnızca doğrulanmış telefon numarası istenir ("openid phone"); ad, e-posta gibi bilgiler alınmaz.
Kimlik bilgileri tanımlı değilse, yerel denemede aynı akış sabit örnek numaralarla gösterilir ("demo").
"""
import base64
import json
import os
import secrets
import ssl
import time
import urllib.request
from urllib.parse import urlencode

import certifi
from flask import current_app, session

from app.services.phone import normalize_mobile

TIMEOUT_SECONDS = 10
# Turkcell sayfasında onay için tanınan süre ve doğrulanan numarayla kaydı bitirme süresi
_LOGIN_SECONDS = 600
_REGISTER_SECONDS = 1800

# Denemede numara yazdırılmaz: yazdırılsaydı herkes başkasının numarasıyla onun hesabına girebilirdi
DEMO_PHONES = ("0555 000 10 01", "0555 000 10 02")

REAL_SETTINGS = (
    "HIZLI_GIRIS_CLIENT_ID", "HIZLI_GIRIS_CLIENT_SECRET", "HIZLI_GIRIS_USERINFO_URL", "HIZLI_GIRIS_REDIRECT_URI",
)


class FastLoginError(Exception):
    """Numara doğrulanamadı; mesaj günlüğe yazılır, kullanıcıya gösterilmez."""


def mode():
    """'real', 'demo' veya kapalıysa None."""
    config = current_app.config
    if all(config.get(key) for key in REAL_SETTINGS):
        return "real"
    is_production = os.environ.get("FLASK_ENV", "").strip().lower() == "production"
    if config.get("HIZLI_GIRIS_DEMO_ENABLED") and config.get("ENABLE_DEMO_LOGIN") and not is_production:
        return "demo"
    return None


def begin(change_user_id=None):
    """
    Bu tarayıcıya bağlı tek kullanımlık bir istek açar ve yönlendirilecek Turkcell adresini (denemede None) döndürür.
    `change_user_id` verilirse doğrulanan numara giriş için değil, o hesabın yeni numarası olarak kullanılır.
    """
    pending = {"state": secrets.token_urlsafe(32), "nonce": secrets.token_urlsafe(32), "at": int(time.time())}
    if change_user_id is not None:
        pending["change_user_id"] = change_user_id
    session["fast_login_request"] = pending
    if mode() != "real":
        return None
    config = current_app.config
    return config["HIZLI_GIRIS_AUTHORIZE_URL"] + "?" + urlencode({
        "client_id": config["HIZLI_GIRIS_CLIENT_ID"],
        "scope": "openid phone",
        "redirect_uri": config["HIZLI_GIRIS_REDIRECT_URI"],
        "response_type": "code",
        "state": pending["state"],
        "nonce": pending["nonce"],
    })


def pending_request():
    pending = session.get("fast_login_request")
    if not isinstance(pending, dict) or time.time() - pending.get("at", 0) > _LOGIN_SECONDS:
        return None
    return pending


def take_request(state):
    """Dönen `state` bu tarayıcının açtığı istekle aynıysa isteği tüketip döndürür; aksi hâlde None."""
    pending = pending_request()
    session.pop("fast_login_request", None)
    if pending is None or not isinstance(state, str) or not state.isascii():
        return None
    return pending if secrets.compare_digest(pending["state"], state) else None


def issue_demo_code(phone):
    """Deneme ekranında onaylanan örnek numara için Turkcell'in vereceği kodun yerine geçen kodu üretir."""
    code = secrets.token_urlsafe(16)
    session["fast_login_demo"] = {"code": code, "phone": phone}
    return code


def verified_phone(code, nonce):
    """Dönen kodu doğrulanmış telefon numarasına çevirir; başarısızsa FastLoginError."""
    if mode() == "demo":
        issued = session.pop("fast_login_demo", None) or {}
        if not issued or not secrets.compare_digest(issued["code"], str(code)) or issued["phone"] not in DEMO_PHONES:
            raise FastLoginError("Deneme kodu geçersiz.")
        return issued["phone"]

    config = current_app.config
    credentials = f"{config['HIZLI_GIRIS_CLIENT_ID']}:{config['HIZLI_GIRIS_CLIENT_SECRET']}".encode()
    token = _request(
        config["HIZLI_GIRIS_TOKEN_URL"],
        "Basic " + base64.b64encode(credentials).decode(),
        {"grant_type": "authorization_code", "code": code, "redirect_uri": config["HIZLI_GIRIS_REDIRECT_URI"]},
    )
    claims = _id_token_claims(token.get("id_token"))
    audience = claims.get("aud")
    if config["HIZLI_GIRIS_CLIENT_ID"] not in (audience if isinstance(audience, list) else [audience]):
        raise FastLoginError("Kimlik belirteci bu site için verilmemiş.")
    if not isinstance(claims.get("nonce"), str) or not secrets.compare_digest(claims["nonce"].encode(), nonce.encode()):
        raise FastLoginError("Kimlik belirteci bu istek için verilmemiş.")
    if not isinstance(claims.get("exp"), (int, float)) or claims["exp"] < time.time():
        raise FastLoginError("Kimlik belirtecinin süresi geçmiş.")

    info = _request(config["HIZLI_GIRIS_USERINFO_URL"], f"Bearer {token.get('access_token')}")
    if not claims.get("sub") or info.get("sub") != claims["sub"]:
        raise FastLoginError("Kullanıcı bilgisi kimlik belirteciyle eşleşmiyor.")
    if info.get("phone_number_verified") not in (True, "true"):
        raise FastLoginError("Telefon numarası doğrulanmamış veya paylaşılmamış.")
    phone = normalize_mobile(str(info.get("phone_number") or ""))
    if phone is None:
        raise FastLoginError("Türkiye cep telefonu numarası gelmedi.")
    return phone


def _id_token_claims(id_token):
    """
    Belirtecin içeriğini okur. İmza ayrıca denetlenmez: belirteç tarayıcıdan değil, sertifikası doğrulanan TLS
    bağlantısıyla doğrudan Turkcell'den alınır (OpenID Connect Core 3.1.3.7, madde 6).
    """
    try:
        payload = str(id_token).split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except (IndexError, ValueError) as exc:
        raise FastLoginError("Kimlik belirteci okunamadı.") from exc
    if not isinstance(claims, dict):
        raise FastLoginError("Kimlik belirteci okunamadı.")
    return claims


def _request(url, authorization, form=None):
    request = urllib.request.Request(
        url,
        data=urlencode(form).encode() if form else None,
        headers={"Authorization": authorization, "Accept": "application/json"},
    )
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=context) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise FastLoginError(f"Hızlı Giriş servisine ulaşılamadı: {type(exc).__name__}") from exc
    if not isinstance(body, dict):
        raise FastLoginError("Hızlı Giriş servisi beklenmeyen bir cevap verdi.")
    return body


# --- Doğrulanan numaranın başka bir hesapta yazılı olması ---


def remember_claim(phone):
    """Numara, hiç doğrulanmamış bir hesapta yazılı; hesabın sahibi olduğu anlaşılana kadar oturumda tutulur."""
    session["fast_login_claim"] = {"phone": phone, "at": int(time.time())}


def claimed_phone():
    claim = session.get("fast_login_claim")
    if not isinstance(claim, dict) or time.time() - claim.get("at", 0) > _LOGIN_SECONDS:
        return None
    return claim.get("phone")


def forget_claim():
    session.pop("fast_login_claim", None)


# --- Doğrulanan numarayla kayıt ---


def remember_phone(phone):
    """Hesabı olmayan kişinin doğrulanmış numarasını kayıt formu bitene kadar oturumda tutar."""
    session["fast_login_phone"] = {"phone": phone, "at": int(time.time())}


def remembered_phone():
    verified = session.get("fast_login_phone")
    if not isinstance(verified, dict) or time.time() - verified.get("at", 0) > _REGISTER_SECONDS:
        return None
    return verified.get("phone")
