"""
Turkcell Mesaj Üssü ile SMS gönderimi. Ayrıntı ve doğrulanması gerekenler: docs/sms-bildirimleri.md

Hesap bilgileri tanımlı değilse hiçbir yere istek gitmez; deneme açıksa gidecek mesaj yalnızca sitede gösterilir.
"""
import json
import re
import ssl
import urllib.request
from datetime import timedelta

import certifi
from flask import current_app

TIMEOUT_SECONDS = 15
REAL_SETTINGS = ("MESAJ_USSU_USERNAME", "MESAJ_USSU_PASSWORD", "MESAJ_USSU_SENDER")


class SmsError(Exception):
    """Mesaj gönderilemedi; metne telefon numarası veya parola yazılmaz."""


def mode():
    """'real', 'demo' veya kapalıysa None."""
    config = current_app.config
    if all(config.get(key) for key in REAL_SETTINGS):
        return "real"
    return "demo" if config.get("SMS_DEMO_ENABLED") else None


def is_daytime(now_utc):
    """Kimse gece uyandırılmasın: Türkiye saatiyle 09.00-21.00 arasında gönderilir, gece olanlar sabahı bekler."""
    return 9 <= (now_utc + timedelta(hours=3)).hour < 21


def _post(path, payload, token=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["token"] = token
    request = urllib.request.Request(
        current_app.config["MESAJ_USSU_URL"].rstrip("/") + path, data=json.dumps(payload).encode(), headers=headers
    )
    try:
        with urllib.request.urlopen(
            request, timeout=TIMEOUT_SECONDS, context=ssl.create_default_context(cafile=certifi.where())
        ) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:
        raise SmsError(f"Mesaj Üssü'ne ulaşılamadı: {type(exc).__name__}") from exc
    if not isinstance(body, dict):
        raise SmsError("Mesaj Üssü beklenmeyen bir cevap verdi.")
    return body


def login():
    """Kısa süreli belirteç alır; her gönderim turunda yenilenir."""
    config = current_app.config
    token = _post("/login", {
        "username": config["MESAJ_USSU_USERNAME"], "password": config["MESAJ_USSU_PASSWORD"],
    }).get("token")
    if not token or not isinstance(token, str):
        raise SmsError("Mesaj Üssü belirteç vermedi.")
    return token


def send(token, phone, text):
    body = _post("/sms/campaign/create/json", {
        "messageText": text,
        "sender": current_app.config["MESAJ_USSU_SENDER"],
        "campaignName": "Umut Bagi bildirim",
        "receivers": [int("90" + re.sub(r"\D", "", phone)[-10:])],
    }, token)
    if str(body.get("responseCode")) != "200":
        raise SmsError(f"Mesaj Üssü kabul etmedi (kod: {str(body.get('responseCode'))[:20]}).")
