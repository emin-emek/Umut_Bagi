from app import db
from app.models.report import utc_now


class Conversation(db.Model):
    """Eşleşen iki kişinin bir ilan hakkındaki yazışması. Yönetici yalnızca şikâyet edilirse açabilir."""

    __tablename__ = 'conversations'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    listing_id = db.Column(db.Integer, db.ForeignKey('listings.id', ondelete='CASCADE'), nullable=False)
    creator_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    partner_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    # Konuşmayı kapatan kişi; doluyken iki taraf da yazamaz. Şikâyet ve yönetici kararı bunu değiştirmez
    closed_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    reported_by_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    report_reason = db.Column(db.String(20), nullable=True)
    # none -> open -> upheld (yönetici kapattı, kimse açamaz) veya dismissed (sorun bulunmadı)
    report_status = db.Column(db.String(10), default='none', nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False)

    __table_args__ = (
        db.UniqueConstraint('listing_id', 'creator_id', 'partner_id', name='uq_conversation_people'),
        db.CheckConstraint(
            "report_status IN ('none', 'open', 'upheld', 'dismissed')", name='check_conversation_report'
        ),
    )

    listing = db.relationship('Listing')
    creator = db.relationship('User', foreign_keys=[creator_id])
    partner = db.relationship('User', foreign_keys=[partner_id])


class BlockedMessage(db.Model):
    """Denetime takılan, karşı tarafa hiç gösterilmeyen mesaj. Yönetici karar verince silinir."""

    __tablename__ = 'blocked_messages'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey('conversations.id', ondelete='CASCADE'), nullable=False, index=True
    )
    sender_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    kind = db.Column(db.String(10), nullable=False)
    # Kişisel bilgi (T.C. kimlik, telefon, kart, adres) içeriyorsa metin hiç saklanmaz
    body = db.Column(db.String(500), nullable=True)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False, index=True)


class Message(db.Model):
    __tablename__ = 'messages'

    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    conversation_id = db.Column(
        db.Integer, db.ForeignKey('conversations.id', ondelete='CASCADE'), nullable=False, index=True
    )
    sender_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    body = db.Column(db.String(500), nullable=False)
    created_at = db.Column(db.DateTime, default=utc_now, nullable=False, index=True)
    read_at = db.Column(db.DateTime, nullable=True)
