"""Hesap bilgilerinin değişmesi ve hesabın bütün kişisel verileriyle silinmesi."""
from app import db
from app.models.complaint import Complaint
from app.models.document_verification import UploadedDocument, VerificationApplication
from app.models.listing import Listing
from app.models.notification import Notification
from app.models.report import AuditLog, ConsentRecord, HealthReport, ManualVerificationRecord
from app.models.shipment import Shipment
from app.models.user import User
from app.models.user_session import UserSession
from app.services import messages
from app.services.listing_images import delete_uploaded_image
from app.services.notifications import notify, notify_match_ended
from app.services.phone import normalize_mobile
from app.services.report_service import delete_stored_file, detach_listing_references, record_audit_log


def is_package_sent(listing):
    """Kargo kodu elle verilen gönderinin yola çıkıp çıkmadığı bilinmez; çıkmış sayılır."""
    shipment = listing.shipment
    return bool(listing.cargo_code) or (shipment is not None and shipment.status in ('in_transit', 'arrived'))


def update_delivery_contact(user, old_phone, old_address):
    """
    İlanlar telefon ve adresin kopyasını taşır; paket eski adrese gitmesin diye kopyalar da yenilenir.
    İlana özel yazılmış başka bir adrese ve yola çıkmış pakete dokunulmaz.
    Yoldaki bir paket eski bilgilerle gidiyorsa True döner.
    """
    old_mobile = normalize_mobile(old_phone) or old_phone
    sent_with_old = False
    active = Listing.query.filter(
        Listing.status.in_(('open', 'matched')),
        db.or_(
            db.and_(Listing.listing_type == 'need', Listing.created_by == user.id),
            db.and_(Listing.listing_type == 'donation', Listing.matched_donor_id == user.id),
        ),
    )
    for listing in active:
        prefix = 'contact' if listing.listing_type == 'need' else 'claimer'
        phone, address = getattr(listing, f'{prefix}_phone'), getattr(listing, f'{prefix}_address')
        changes = {}
        if phone and user.phone != old_phone and (normalize_mobile(phone) or phone) == old_mobile:
            changes[f'{prefix}_phone'] = user.phone
        if address and user.address != old_address and address == old_address:
            changes[f'{prefix}_address'] = user.address
        if changes and is_package_sent(listing):
            sent_with_old = True
            continue
        for field, value in changes.items():
            setattr(listing, field, value)
    return sent_with_old


def has_package_on_the_way(user):
    """Parası ödenmiş veya kargoya verilmiş bir paket varken hesap silinirse paket sahipsiz kalır."""
    return db.session.query(
        Listing.query.outerjoin(Shipment).filter(
            db.or_(Listing.created_by == user.id, Listing.matched_donor_id == user.id),
            Listing.status == 'matched',
            db.or_(Shipment.status.in_(('paid', 'in_transit', 'arrived')), Listing.cargo_code.isnot(None)),
        ).exists()
    ).scalar()


def _tell_the_other_side(user):
    """Yarım kalan eşleşmelerin karşı tarafına haber verir; kayıtlar silinmeden önce çağrılır."""
    for listing in Listing.query.filter_by(created_by=user.id, status='matched'):
        if listing.listing_type == 'need':
            text = "İhtiyaç sahibinin hesabı kapandı. Paketi göndermeyin."
        else:
            text = "Bağışçının hesabı kapandı, bu bağış gelmeyecek."
            if listing.linked_needs():
                text += " İhtiyaç ilanınız yeniden yayında."
        notify(listing.matched_donor_id, 'match_ended', f"{listing.title}: {text}", listing.id)
    for listing in Listing.query.filter_by(matched_donor_id=user.id, status='matched'):
        text = "Eşleştiğiniz kişinin hesabı kapandı, ilanınız yeniden yayında."
        if listing.listing_type == 'donation':
            text += " Paketi göndermeyin."
        notify_match_ended(listing, text, user.id)


def delete_account(user, actor=None):
    """
    Kullanıcıyı ilanları, raporları, rızaları, bildirimleri ve dosyalarıyla siler; işlemi kendisi tamamlar.
    `actor` silen yöneticidir; kişi kendi hesabını siliyorsa boş bırakılır.
    """
    user_id, role = user.id, user.role
    reports = HealthReport.query.filter_by(user_id=user_id).all()
    applications = VerificationApplication.query.filter_by(user_id=user_id).all()
    documents = UploadedDocument.query.filter_by(user_id=user_id).all()
    stored_files = [item.storage_filename for item in (*reports, *documents) if item.storage_filename]
    listings = Listing.query.filter_by(created_by=user_id).all()
    images = [listing.image_url for listing in listings if listing.image_url]
    report_ids = [report.id for report in reports]

    _tell_the_other_side(user)
    if report_ids:
        AuditLog.query.filter(AuditLog.report_id.in_(report_ids)).update(
            {AuditLog.report_id: None}, synchronize_session=False
        )
    detach_listing_references([listing.id for listing in listings])
    db.session.flush()
    db.session.expire_all()  # Silinen gönderiler ilan üzerinden ikinci kez silinmeye çalışılmasın
    for column in (
        AuditLog.actor_user_id, ManualVerificationRecord.admin_user_id,
        VerificationApplication.verification_reviewer_id, User.verification_reviewer_id,
    ):
        column.class_.query.filter(column == user_id).update({column: None}, synchronize_session=False)

    # Kullanıcının üstlendiği/talep ettiği ilanlarda kişisel veri bırakma; yarım kalan eşleşmeyi yeniden aç
    for listing in Listing.query.filter_by(matched_donor_id=user_id).all():
        final_status = 'open' if listing.status == 'matched' else listing.status
        listing.clear_match()
        listing.status = final_status

    # ON DELETE RESTRICT (consent_record_id) nedeniyle önce başvurular ve raporlar silinir
    for item in (*applications, *reports):
        db.session.delete(item)
    db.session.flush()
    for consent in ConsentRecord.query.filter_by(user_id=user_id).all():
        db.session.delete(consent)
    db.session.flush()

    UserSession.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    messages.delete_for_user(user_id)
    Notification.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    Complaint.query.filter_by(user_id=user_id).delete(synchronize_session=False)
    db.session.delete(user)
    db.session.flush()

    record_audit_log(
        actor_user_id=actor.id if actor else None,
        actor_role=actor.role if actor else role,
        action='user_deleted',
        details=f"Kullanıcı #{user_id} ({role}) " + ("yönetici tarafından silindi." if actor else "hesabını kendisi sildi."),
    )
    db.session.commit()

    for filename in stored_files:
        delete_stored_file(filename)
    for image_url in images:
        delete_uploaded_image(image_url)
