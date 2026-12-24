"""
Paycell TEST ortamında ödeme. Gerçek para çekmez; canlı sunucu adresi bu dosyada bilerek yoktur.

Aşağıdaki hesap ve kart, Paycell'in belgeleri denemek isteyenler için herkese açık yayımladığı test değerleridir:
https://www.paycell.com.tr/kurumsal/sikca-sorulan-sorular/sanal-pos ("Genel Entegrasyon TEST ve PREPROD Bilgileri")
Kullanıcıdan kart bilgisi alınmaz; Paycell'e ad, telefon, adres veya sipariş kodu gönderilmez.
"""
import base64
import hashlib
import json
import secrets
import ssl
import urllib.request
from datetime import datetime

import certifi
from flask import current_app

TOKEN_URL = "https://omccstb.turkcell.com.tr/paymentmanagement/rest/getCardTokenSecure"
PROVISION_URL = "https://tpay-test.turkcell.com.tr/tpay/provision/services/restful/getCardToken/provisionAll/"
APPLICATION_NAME = "PAYCELLTEST"
APPLICATION_PASSWORD = "PaycellTestPassword"
SECURE_CODE = "PAYCELL12345"
MERCHANT_CODE = "9998"
TEST_CARD = {"number": "5571135571135575", "month": "12", "year": "28", "cvc": "000"}
# Servis bir telefon numarası istiyor; belgelerdeki örnek numara gönderilir
SAMPLE_MSISDN = "905591111177"
TIMEOUT_SECONDS = 10


class PaycellError(Exception):
    """Test ortamına ulaşılamadı veya ödeme kabul edilmedi."""


def is_enabled():
    return bool(current_app.config.get("PAYCELL_TEST_ENABLED"))


def _post(url, payload):
    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json"},
    )
    context = ssl.create_default_context(cafile=certifi.where())
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS, context=context) as response:
            body = json.loads(response.read().decode("utf-8"))
    except (OSError, ValueError) as exc:  # URLError ve zaman aşımı OSError, bozuk JSON ValueError'dur
        raise PaycellError(f"Paycell test ortamına ulaşılamadı: {type(exc).__name__}") from exc
    if not isinstance(body, dict):
        raise PaycellError("Paycell test ortamı beklenmeyen bir cevap verdi.")
    return body


def _digest(text):
    return base64.b64encode(hashlib.sha256(text.encode("utf-8")).digest()).decode("ascii")


def _sign(*parts):
    """Belgelerdeki iki aşamalı imza: önce parola özeti, sonra alanlarla birlikte büyük harfle ikinci özet."""
    security = _digest((APPLICATION_PASSWORD + APPLICATION_NAME).upper())
    return _digest("".join((APPLICATION_NAME, *parts, SECURE_CODE, security)).upper())


def _transaction_id():
    return "001" + "".join(secrets.choice("0123456789") for _ in range(17))


def _timestamp():
    return datetime.now().strftime("%Y%m%d%H%M%S%f")[:17]


def _check(header):
    if str((header or {}).get("responseCode")) != "0":
        raise PaycellError(f"Paycell test ödemesi kabul edilmedi: {(header or {}).get('responseDescription')}")


def _card_token():
    transaction_id, sent_at = _transaction_id(), _timestamp()
    body = _post(TOKEN_URL, {
        "header": {
            "applicationName": APPLICATION_NAME, "transactionId": transaction_id, "transactionDateTime": sent_at,
        },
        "creditCardNo": TEST_CARD["number"],
        "expireDateMonth": TEST_CARD["month"],
        "expireDateYear": TEST_CARD["year"],
        "cvcNo": TEST_CARD["cvc"],
        "hashData": _sign(transaction_id, sent_at),
    })
    header, token = body.get("header") or {}, body.get("cardToken") or ""
    _check(header)
    expected = _sign(transaction_id, str(header.get("responseDateTime")), str(header.get("responseCode")), token)
    if not token or not secrets.compare_digest(expected.encode(), str(body.get("hashData")).encode()):
        raise PaycellError("Paycell cevabının imzası doğrulanamadı.")
    return token


def pay_test(amount_kurus):
    """Test kartıyla ödeme yapar, Paycell'in işlem numarasını döndürür; başarısızsa PaycellError."""
    token = _card_token()
    body = _post(PROVISION_URL, {
        "requestHeader": {
            "applicationName": APPLICATION_NAME,
            "applicationPwd": APPLICATION_PASSWORD,
            "clientIPAddress": "127.0.0.1",
            "transactionDateTime": _timestamp(),
            "transactionId": _transaction_id(),
        },
        "cardToken": token,
        "amount": str(amount_kurus),
        "currency": "TRY",
        "merchantCode": MERCHANT_CODE,
        "msisdn": SAMPLE_MSISDN,
        "paymentType": "SALE",
        "paymentMethodType": "CREDIT_CARD",
        "referenceNumber": _transaction_id(),
    })
    _check(body.get("responseHeader"))
    if not body.get("orderId"):
        raise PaycellError("Paycell işlem numarası vermedi.")
    return str(body["orderId"])[:64]
