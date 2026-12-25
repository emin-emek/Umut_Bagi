"""Turkcell Hızlı Giriş ile giriş ve kayıt sayfaları."""
from flask import Blueprint, abort, current_app, g, make_response, redirect, render_template, request, url_for
from sqlalchemy.exc import IntegrityError

from app import db
from app.models.report import utc_now
from app.models.user import User
from app.models.user_session import UserSession
from app.security import get_current_user, login_required, login_user_session, rate_limit
from app.services import fast_login
from app.services.account import update_delivery_contact
from app.services.report_service import record_audit_log

fast_login_bp = Blueprint('fast_login', __name__, url_prefix='/hizli-giris')


def _back_to_sign_in(result):
    return redirect(url_for('pages.auth_view', hizli=result))


def _back_to_account(result):
    return redirect(url_for('pages.account_view', numara=result))


@fast_login_bp.route('/basla', methods=['POST'])
@rate_limit("fast_login", "FAST_LOGIN_RATE_LIMIT", "FAST_LOGIN_RATE_WINDOW_SECONDS", 20, 300)
def start():
    """Kişiyi numarasını onaylaması için Turkcell'e (denemede deneme ekranına) yönlendirir."""
    if fast_login.mode() is None:
        abort(404)
    return redirect(fast_login.begin() or url_for('fast_login.demo'))


@fast_login_bp.route('/numara-degistir', methods=['POST'])
@login_required
@rate_limit("fast_login", "FAST_LOGIN_RATE_LIMIT", "FAST_LOGIN_RATE_WINDOW_SECONDS", 20, 300)
def change_number():
    """Parolası olmayan kişinin yeni numarasını doğrulatır; yanlış yazılan numara hesabı başkasına açardı."""
    if fast_login.mode() is None or g.current_user.role == 'admin' or g.current_user.password_hash:
        abort(404)
    return redirect(fast_login.begin(change_user_id=g.current_user.id) or url_for('fast_login.demo'))


def _finish_number_change(user_id, phone):
    user = get_current_user()
    if user is None or user.id != user_id or user.password_hash:
        return 'hata'
    if User.query.filter(User.login_phone == phone, User.id != user.id).first():
        return 'dolu'
    old_phone = user.phone
    user.phone = user.login_phone = phone
    user.phone_verified_at = utc_now()
    update_delivery_contact(user, old_phone, user.address)
    record_audit_log(
        actor_user_id=user.id, actor_role=user.role, action='phone_changed',
        details=f"Kullanıcı #{user.id} giriş numarasını Hızlı Giriş ile değiştirdi.",
    )
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return 'dolu'
    return 'tamam'


@fast_login_bp.route('/deneme', methods=['GET', 'POST'])
def demo():
    """Turkcell'in onay adımını sabit örnek numaralarla gösterir; gerçek servise bağlanmaz."""
    if fast_login.mode() != 'demo':
        abort(404)
    pending = fast_login.pending_request()
    if pending is None:
        return _back_to_sign_in('hata')
    if request.method == 'GET':
        response = make_response(render_template('fast_login_demo.html', phones=fast_login.DEMO_PHONES))
        response.headers['Cache-Control'] = 'no-store'
        return response
    phone = request.form.get('phone')
    if request.form.get('answer') != 'yes' or phone not in fast_login.DEMO_PHONES:
        return redirect(url_for('fast_login.callback', error='access_denied', state=pending['state']))
    return redirect(url_for('fast_login.callback', code=fast_login.issue_demo_code(phone), state=pending['state']))


@fast_login_bp.route('/donus', methods=['GET'])
@rate_limit("fast_login", "FAST_LOGIN_RATE_LIMIT", "FAST_LOGIN_RATE_WINDOW_SECONDS", 20, 300)
def callback():
    """Turkcell'den dönen kişinin numarasını doğrular; hesabı varsa girişini yapar, yoksa kayda yönlendirir."""
    if fast_login.mode() is None:
        abort(404)
    pending = fast_login.take_request(request.args.get('state'))
    if pending is None:
        return _back_to_sign_in('hata')
    change_user_id = pending.get('change_user_id')
    go_back = _back_to_sign_in if change_user_id is None else _back_to_account
    if request.args.get('error') or not request.args.get('code'):
        return go_back('iptal')
    try:
        phone = fast_login.verified_phone(request.args['code'], pending['nonce'])
    except fast_login.FastLoginError as exc:
        current_app.logger.warning("Hızlı Giriş tamamlanamadı: %s", exc)
        return go_back('hata')
    if change_user_id is not None:
        return _back_to_account(_finish_number_change(change_user_id, phone))

    user = User.query.filter_by(login_phone=phone).first()
    if user is None:
        fast_login.remember_phone(phone)
        return _back_to_sign_in('kayit')
    if user.role == 'admin':
        # Yönetici hesabı sağlık verisine eriştiği için parola ve ikinci adımı atlayamaz
        return _back_to_sign_in('yonetici')

    result = 'tamam'
    if user.phone_verified_at is None:
        # Numara daha önce doğrulanmamıştı; hesabı numaranın sahibi olmayan biri açmış olabilir.
        # Onun bildiği parola ve açık oturumları kapatılır, hesap numaranın gerçek sahibine geçer.
        had_password = bool(user.password_hash)
        user.phone_verified_at = utc_now()
        user.password_hash = None
        UserSession.query.filter_by(user_id=user.id).delete(synchronize_session=False)
        record_audit_log(
            actor_user_id=user.id, actor_role=user.role, action='phone_verified',
            details=f"Kullanıcı #{user.id} telefonunu Hızlı Giriş ile doğruladı.",
        )
        db.session.commit()
        if had_password:
            result = 'parola'
    login_user_session(user)
    return _back_to_sign_in(result)
