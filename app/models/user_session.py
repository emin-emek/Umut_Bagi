from app import db
from app.models.report import utc_now


class UserSession(db.Model):
    """
    Sunucuda iptal edilebilen oturum. Çerezde rastgele bir belirteç, burada yalnızca özeti durur;
    satır silinince çerezin kopyası da geçersizleşir.
    """

    __tablename__ = "user_sessions"

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)
    last_seen_at = db.Column(db.DateTime, default=utc_now, nullable=False)
