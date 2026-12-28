from flask import Blueprint, abort, current_app, g, make_response, redirect, render_template, request, url_for

from app import db
from app.models.listing import Listing
from app.models.notification import Notification
from app.models.report import utc_now
from app.privacy import ACCOUNT_CONSENT_TEXT, REPORT_CONSENT_TEXT, notice_sections
from app.security import admin_required, get_current_user, login_required
from app.routes.auth import is_demo_account
from app.routes.main import is_visible_to
from app.routes.shipments import branch_is_open
from app.services import fast_login, messages, sms
from app.services.masking import mask_name
from app.services.account import has_package_on_the_way
from app.services.complaints import REASONS
from app.services.device_specs import form_schema
from app.services.matching import DEVICE_TYPES
from app.services.photo_assistant import CATEGORIES
from app.services.notifications import can_receive_sms, sms_text
from app.services.shipping import codes_enabled

pages_bp = Blueprint('pages', __name__)

# Hızlı Giriş'ten dönüşte gösterilecek metin; adresteki değer olduğu gibi yazılmaz
_FAST_LOGIN_MESSAGES = {
    'hata': "Numaranız doğrulanamadı. Yeniden deneyin veya parolanızla girin.",
    'iptal': "Hızlı Giriş'ten vazgeçtiniz. Yeniden deneyebilir veya parolanızla girebilirsiniz.",
    'yonetici': "Yönetici hesaplarına güvenlik için e-posta, parola ve doğrulama koduyla girilir.",
    'kayit': "Numaranız doğrulandı. Hesabınızı açmak için birkaç bilgi kaldı.",
    'tamam': "Giriş yapıldı.",
    'hesap': "Numaranız doğrulandı. Bu numara daha önce açılmış bir hesapta yazılı.",
    'yanlis': "Parola hatalı. Yeniden deneyin.",
}

_NUMBER_MESSAGES = {
    'tamam': "Yeni numaranız doğrulandı. Artık bu numarayla girersiniz.",
    'iptal': "Numara değiştirmekten vazgeçtiniz. Eski numaranız duruyor.",
    'hata': "Yeni numara doğrulanamadı. Eski numaranız duruyor, yeniden deneyebilirsiniz.",
    'dolu': "Bu numarayla açılmış başka bir hesap var. Eski numaranız duruyor.",
}


@pages_bp.route('/')
def index():
    """Ana sayfa / Dashboard arayüzünü döndürür."""
    # Açık ilanlar yalnızca üyelere gösterilir; ziyaretçi önce sitenin nasıl işlediğini görür
    return render_template(
        'index.html',
        is_member=get_current_user() is not None,
        account_deleted=request.args.get('hesap') == 'silindi',
    )


@pages_bp.route('/listings-view')
def listings_view():
    """İlan listeleme ve ilan açma arayüzünü döndürür."""
    return render_template(
        'listings.html',
        report_consent_text=REPORT_CONSENT_TEXT,
        offer_expire_hours=current_app.config['MATCH_OFFER_EXPIRE_HOURS'],
        device_schema=form_schema(DEVICE_TYPES, CATEGORIES),
        complaint_reasons=REASONS,
        photo_draft_enabled=bool(current_app.config.get('EVREN_API_KEY')),
    )


@pages_bp.route('/auth/view')
def auth_view():
    """Giriş Yap / Kayıt Ol arayüzünü (auth.html) döndürür."""
    result = request.args.get('hizli')
    verified_phone = fast_login.remembered_phone()
    asks_for_account = result in ('hesap', 'yanlis') and fast_login.claimed_phone() is not None
    if result in ('hesap', 'yanlis') and not asks_for_account:
        result = 'hata'
    response = make_response(render_template(
        'auth.html',
        account_consent_text=ACCOUNT_CONSENT_TEXT,
        fast_login_mode=fast_login.mode(),
        fast_login_result=result if result in _FAST_LOGIN_MESSAGES else None,
        fast_login_message=_FAST_LOGIN_MESSAGES.get(result) if result != 'kayit' or verified_phone else None,
        verified_phone=None if asks_for_account else verified_phone,
        asks_for_account=asks_for_account,
    ))
    if verified_phone or asks_for_account:
        response.headers["Cache-Control"] = "no-store"
    return response


@pages_bp.route('/aydinlatma')
def privacy_notice_view():
    """Kişisel verilere ilişkin aydınlatma metnini döndürür."""
    return render_template('privacy.html', sections=notice_sections())


# Bildirime tıklayınca açılan ilan kartının düğme yazısı
_LISTING_LINK_LABELS = {
    'donation_requested': "Ne yapacağımı gör",
    'cargo_code_ready': "Kargo kodunu gör",
    'package_shipped': "Paketi gör",
    'package_arrived': "Teslim aldığımı bildir",
}


def _notification_link(item, user):
    """Bildirimin anlattığı işin yapıldığı (adres, düğme yazısı); gidilecek yer yoksa (None, None)."""
    listings_url = url_for('pages.listings_view')
    if item.kind == 'listing_removed':
        return None, None
    if item.kind == 'phone_released':
        return url_for('pages.account_view'), "Numaramı düzelt"
    if item.kind == 'application_decided':
        return f"{listings_url}#verification-banner", "Başvurumu gör"
    if item.kind == 'donation_offered':
        return f"{listings_url}#suggestion-box", "Öneriye cevap ver"
    listing = db.session.get(Listing, item.listing_id) if item.listing_id else None
    if item.kind in ('message_received', 'conversation_update', 'complaint_decided'):
        if messages.can_read(listing, user) and messages.find_conversation(listing):
            label = "Mesajı oku" if item.kind == 'message_received' else "Konuşmayı aç"
            return url_for('pages.conversation_view', listing_id=listing.id), label
        if item.kind != 'complaint_decided':
            return url_for('pages.messages_view'), "Mesajları aç"
    # Kapanan veya başkasına geçen ilanın kartı açılamaz; o zaman yalnızca İlanlar sayfasına gidilir
    if listing is not None and is_visible_to(listing, user):
        return f"{listings_url}#listing-{listing.id}", _LISTING_LINK_LABELS.get(item.kind, "İlanı aç")
    return listings_url, "İlanlara git"


@pages_bp.route('/bildirimler')
@login_required
def notifications_view():
    """Kişinin bildirimlerini gösterir ve okundu sayar."""
    user = g.current_user
    items = (
        Notification.query.filter_by(user_id=user.id).order_by(Notification.id.desc()).limit(50).all()
    )
    rows = [
        {
            "text": item.text,
            "link": _notification_link(item, user),
            "created_at": item.created_at.isoformat() + "Z",
            "is_new": item.read_at is None,
            "sms_status": item.sms_status,
            "sms_text": sms_text(item.kind),
        }
        for item in items
    ]
    response = make_response(render_template(
        'notifications.html',
        rows=rows,
        sms_mode=sms.mode(),
        sms_enabled=user.sms_enabled,
        phone_verified=user.phone_verified_at is not None,
        can_receive_sms=can_receive_sms(user),
    ))
    response.headers["Cache-Control"] = "no-store"
    Notification.query.filter_by(user_id=user.id, read_at=None).update(
        {"read_at": utc_now()}, synchronize_session=False
    )
    db.session.commit()
    return response


@pages_bp.route('/bildirimler/tercih', methods=['POST'])
@login_required
def notification_preference():
    """SMS bildirimlerini açar veya kapatır; sitedeki bildirimler her durumda kalır."""
    g.current_user.sms_enabled = request.form.get('sms') == 'on'
    db.session.commit()
    return redirect(url_for('pages.notifications_view'))


@pages_bp.route('/mesajlar')
@login_required
def messages_view():
    """Kişinin eşleştiği kişilerle konuşmalarını listeler."""
    if g.current_user.role == 'admin':
        return redirect(url_for('pages.admin_view'))
    response = make_response(render_template('messages.html', rows=messages.conversation_rows(g.current_user)))
    response.headers["Cache-Control"] = "no-store"
    return response


@pages_bp.route('/mesajlar/<int:listing_id>')
@login_required
def conversation_view(listing_id):
    """Tek konuşma; mesajlar sayfa açılınca API'den gelir."""
    listing = db.session.get(Listing, listing_id)
    if not messages.can_read(listing, g.current_user):
        abort(404)
    response = make_response(render_template(
        'conversation.html',
        listing=listing,
        person=mask_name(messages.other_person(listing, g.current_user).name),
        ready_texts=messages.READY_TEXTS.get(g.current_user.role, ()),
        reasons=messages.REASONS,
        max_length=messages.MAX_LENGTH,
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


@pages_bp.route('/hesabim')
@login_required
def account_view():
    """Kişinin kendi bilgilerini değiştirdiği ve hesabını sildiği sayfa."""
    user = g.current_user
    if user.role == 'admin':
        return redirect(url_for('pages.admin_view'))
    result = request.args.get('numara')
    response = make_response(render_template(
        'account.html',
        user=user,
        name_locked=user.role == 'disabled' and user.is_verified,
        has_password=bool(user.password_hash),
        fast_login_mode=fast_login.mode(),
        number_message=_NUMBER_MESSAGES.get(result),
        number_changed=result == 'tamam',
        is_demo=is_demo_account(user),
        package_on_the_way=has_package_on_the_way(user),
        contact=current_app.config['DATA_CONTROLLER_CONTACT'],
    ))
    response.headers["Cache-Control"] = "no-store"
    return response


@pages_bp.route('/admin')
@login_required
@admin_required
def admin_view():
    """Vakıf Yönetim Paneli (admin.html) arayüzünü döndürür."""
    return render_template(
        'admin.html',
        codes_enabled=codes_enabled(),
        branch_open=branch_is_open(g.current_user),
        complaint_reasons=REASONS,
    )
