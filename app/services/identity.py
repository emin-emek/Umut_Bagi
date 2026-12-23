"""Aynı T.C. kimlik numarasıyla birden çok hesabın onaylanmasını önleyen anahtarlı özet."""
import hashlib
import hmac

from flask import current_app

from app import db
from app.models.user import User


class IdentityAlreadyUsed(Exception):
    """T.C. kimlik numarası başka bir hesabın onayında kullanılmış."""

    def __init__(self, user_id):
        super().__init__(user_id)
        self.user_id = user_id


def hash_tc(tc_no):
    """
    T.C. kimlik numarasının HMAC-SHA256 özetini döndürür. Numara uzayı küçük olduğundan düz özet
    denenerek çözülebilir; anahtar bu yüzden zorunludur. REPORT_ENCRYPTION_KEY değişirse özetler eşleşmez.
    """
    key = current_app.config.get("REPORT_ENCRYPTION_KEY")
    if not key:
        raise RuntimeError("REPORT_ENCRYPTION_KEY yapılandırılmamış.")
    key_bytes = key.encode("utf-8") if isinstance(key, str) else key
    purpose_key = hmac.new(key_bytes, b"umut-bagi:tc-hash:v1", hashlib.sha256).digest()
    return hmac.new(purpose_key, tc_no.encode("ascii"), hashlib.sha256).hexdigest()


def claim_identity(user, tc_no):
    """
    Onaylanan hesabı kimlik numarasının özetine bağlar. Eşzamanlı iki onayı users.tc_hash üzerindeki
    benzersizlik kısıtı durdurur (flush sırasında IntegrityError).
    """
    digest = hash_tc(tc_no)
    owner = User.query.filter(User.tc_hash == digest, User.id != user.id).first()
    if owner is not None:
        raise IdentityAlreadyUsed(owner.id)
    user.tc_hash = digest


def identity_conflict_message(user_id=None):
    """Yalnızca yöneticiye gösterilir; başvuru sahibine başka hesabın varlığı söylenmez."""
    owner = f"{user_id} numaralı hesabın" if user_id else "başka bir hesabın"
    return f"Bu T.C. kimlik numarası {owner} onayında kullanılmış. Aynı raporla ikinci hesap onaylanamaz."
