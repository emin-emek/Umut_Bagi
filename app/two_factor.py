"""Yönetici girişinde ikinci adım: telefondaki doğrulama uygulamasının ürettiği tek kullanımlık kod (TOTP)."""
import time

import pyotp
import segno

from app import db
from app.models.report import utc_now
from app.services.report_service import get_fernet

ISSUER = "Umut Bağı"
STEP_SECONDS = 30


def _secret(user):
    return get_fernet().decrypt(user.totp_secret_encrypted.encode("utf-8")).decode("utf-8")


def enrollment(user):
    """Kurulumu tamamlanmamış yönetici için gizli anahtarı (yoksa üreterek) ve karekodu döndürür."""
    if user.totp_confirmed_at is not None:
        raise RuntimeError("İki adımlı doğrulama zaten kurulmuş.")
    if not user.totp_secret_encrypted:
        user.totp_secret_encrypted = get_fernet().encrypt(pyotp.random_base32().encode("utf-8")).decode("utf-8")
        db.session.commit()
    secret = _secret(user)
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.email, issuer_name=ISSUER)
    return {"secret": secret, "qr": segno.make(uri, error="m").svg_data_uri(scale=5, border=2, light="#fff")}


def verify_code(user, code):
    """
    Kodu bir önceki ve sonraki 30 saniyelik dilimle birlikte denetler (telefon saati kayması için).
    Kullanılan dilim atomik olarak kaydedilir; aynı kod ikinci kez kabul edilmez.
    """
    if not user.totp_secret_encrypted or not (code.isdigit() and len(code) == 6):
        return False
    totp = pyotp.TOTP(_secret(user))
    current = int(time.time()) // STEP_SECONDS
    for step in (current - 1, current, current + 1):
        if not pyotp.utils.strings_equal(totp.at(step * STEP_SECONDS), code):
            continue
        model = type(user)
        updated = model.query.filter(
            model.id == user.id,
            db.or_(model.totp_last_step.is_(None), model.totp_last_step < step),
        ).update({"totp_last_step": step}, synchronize_session=False)
        if updated and user.totp_confirmed_at is None:
            user.totp_confirmed_at = utc_now()
        db.session.commit()
        return bool(updated)
    return False
