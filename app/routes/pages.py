from flask import Blueprint, current_app, g, make_response, render_template, request
from app.privacy import ACCOUNT_CONSENT_TEXT, REPORT_CONSENT_TEXT, notice_sections
from app.security import admin_required, get_current_user, login_required
from app.routes.shipments import branch_is_open
from app.services import fast_login
from app.services.device_specs import form_schema
from app.services.matching import DEVICE_TYPES
from app.services.shipping import codes_enabled

pages_bp = Blueprint('pages', __name__)

# Hızlı Giriş'ten dönüşte gösterilecek metin; adresteki değer olduğu gibi yazılmaz
_FAST_LOGIN_MESSAGES = {
    'hata': "Numaranız doğrulanamadı. Yeniden deneyin veya parolanızla girin.",
    'iptal': "Hızlı Giriş'ten vazgeçtiniz. Yeniden deneyebilir veya parolanızla girebilirsiniz.",
    'yonetici': "Yönetici hesaplarına güvenlik için e-posta, parola ve doğrulama koduyla girilir.",
    'kayit': "Numaranız doğrulandı. Hesabınızı açmak için birkaç bilgi kaldı.",
    'tamam': "Giriş yapıldı.",
    'parola': "Numaranız doğrulandı. Güvenliğiniz için bu hesabın eski parolası kapatıldı; artık Hızlı Giriş ile girersiniz.",
}


@pages_bp.route('/')
def index():
    """Ana sayfa / Dashboard arayüzünü döndürür."""
    # Açık ilanlar yalnızca üyelere gösterilir; ziyaretçi önce sitenin nasıl işlediğini görür
    return render_template('index.html', is_member=get_current_user() is not None)


@pages_bp.route('/listings-view')
def listings_view():
    """İlan listeleme ve ilan açma arayüzünü döndürür."""
    return render_template(
        'listings.html',
        report_consent_text=REPORT_CONSENT_TEXT,
        offer_expire_hours=current_app.config['MATCH_OFFER_EXPIRE_HOURS'],
        device_schema=form_schema(DEVICE_TYPES),
        photo_draft_enabled=bool(current_app.config.get('EVREN_API_KEY')),
    )


@pages_bp.route('/auth/view')
def auth_view():
    """Giriş Yap / Kayıt Ol arayüzünü (auth.html) döndürür."""
    result = request.args.get('hizli')
    verified_phone = fast_login.remembered_phone()
    response = make_response(render_template(
        'auth.html',
        account_consent_text=ACCOUNT_CONSENT_TEXT,
        fast_login_mode=fast_login.mode(),
        fast_login_result=result if result in _FAST_LOGIN_MESSAGES else None,
        fast_login_message=_FAST_LOGIN_MESSAGES.get(result) if result != 'kayit' or verified_phone else None,
        verified_phone=verified_phone,
    ))
    if verified_phone:
        response.headers["Cache-Control"] = "no-store"
    return response


@pages_bp.route('/aydinlatma')
def privacy_notice_view():
    """Kişisel verilere ilişkin aydınlatma metnini döndürür."""
    return render_template('privacy.html', sections=notice_sections())


@pages_bp.route('/admin')
@login_required
@admin_required
def admin_view():
    """Vakıf Yönetim Paneli (admin.html) arayüzünü döndürür."""
    return render_template('admin.html', codes_enabled=codes_enabled(), branch_open=branch_is_open(g.current_user))
