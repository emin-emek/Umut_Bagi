from flask import Blueprint, current_app, g, render_template
from app.privacy import ACCOUNT_CONSENT_TEXT, REPORT_CONSENT_TEXT, notice_sections
from app.security import admin_required, get_current_user, login_required
from app.routes.shipments import branch_is_open
from app.services.device_specs import form_schema
from app.services.matching import DEVICE_TYPES
from app.services.shipping import codes_enabled

pages_bp = Blueprint('pages', __name__)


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
    return render_template('auth.html', account_consent_text=ACCOUNT_CONSENT_TEXT)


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
