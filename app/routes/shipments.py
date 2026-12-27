"""Alıcısı gizli paketlerin sayfaları: deneme mağazası (bağışçı), paket etiketi ve deneme kargo şubesi."""
import functools
import os

import segno
from flask import Blueprint, abort, current_app, g, make_response, redirect, render_template, request, url_for

from app import db
from app.security import get_current_user, login_required, rate_limit
from app.services import paycell
from app.services.report_service import record_audit_log
from app.services.shipping import (
    CARRIER_EVENTS,
    apply_carrier_event,
    codes_enabled,
    find_shipment,
    format_price,
    is_enabled,
    mark_paid,
    products_for,
)

shipment_pages_bp = Blueprint('shipments', __name__)


def _shop_required(fn):
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        if not is_enabled():
            abort(404)
        return fn(*args, **kwargs)

    return wrapper


def branch_is_open(user):
    """
    Deneme kargo şubesini kim açabilir? Yönetici; ayrıca parolasız demo girişi açık olan yerel denemede herkes.
    Kodu bağışçı da bildiği için başka durumda kendi paketini "teslim edildi" gösterebilirdi.
    """
    if not is_enabled():
        return False
    local_demo = (
        current_app.config.get("ENABLE_DEMO_LOGIN", False)
        and os.environ.get("FLASK_ENV", "").strip().lower() != "production"
    )
    return local_demo or (user is not None and user.role == 'admin')


def _no_store(body, status=200):
    response = make_response(body, status)
    response.headers["Cache-Control"] = "no-store"
    return response


def _log(action, shipment, details):
    record_audit_log(
        actor_user_id=g.current_user.id,
        actor_role=g.current_user.role,
        action=action,
        listing_id=shipment.listing_id,
        details=details,
    )


# --- Deneme mağazası (bağışçı) ---


def _own_order(code):
    order = find_shipment(code)
    # Başkasının kodu ile olmayan kod ayırt edilemez
    if order is None or order.source != 'shop' or order.listing.matched_donor_id != g.current_user.id:
        abort(404)
    return order


def _render_shop(order, error=None, status=200):
    """Alıcıya ait hiçbir bilgi şablona verilmez."""
    return _no_store(render_template(
        'shop.html',
        listing_id=order.listing_id,
        code=order.code,
        status=order.status,
        item=order.item,
        price=format_price(order.price_kurus) if order.price_kurus else None,
        payment_ref=order.payment_ref,
        products=[(p.id, p.name, format_price(p.price_kurus)) for p in products_for(order.listing)],
        error=error,
    ), status)


@shipment_pages_bp.route('/deneme-magaza/<code>', methods=['GET'])
@login_required
@_shop_required
def shop_view(code):
    """İhtiyaca uyan ürünleri veya verilmiş siparişin durumunu gösterir."""
    return _render_shop(_own_order(code))


def _chosen_product(order, product_id):
    return next((p for p in products_for(order.listing) if p.id == product_id), None)


@shipment_pages_bp.route('/deneme-magaza/<code>/odeme', methods=['GET'])
@login_required
@_shop_required
def shop_checkout(code):
    """Paycell test ortamıyla veya (kapalıysa) örnek ekranla ödeme adımı; kart bilgisi istenmez."""
    order = _own_order(code)
    if order.status != 'created':
        return redirect(url_for('shipments.shop_view', code=order.code))
    product = _chosen_product(order, request.args.get('product'))
    if product is None:
        return _render_shop(order, "Lütfen bir ürün seçin.", 400)
    return _render_checkout(order, product)


def _render_checkout(order, product, error=None, status=200):
    return _no_store(render_template(
        'checkout.html',
        code=order.code,
        product=product,
        price=format_price(product.price_kurus),
        test_card_end=paycell.TEST_CARD["number"][-4:] if paycell.is_enabled() else None,
        error=error,
    ), status)


@shipment_pages_bp.route('/deneme-magaza/<code>/ode', methods=['POST'])
@login_required
@_shop_required
def shop_pay(code):
    """Deneme ödemesi: gerçek para çekilmez, kart bilgisi istenmez."""
    order = _own_order(code)
    product = _chosen_product(order, request.form.get('product'))
    if product is None:
        return _render_shop(order, "Lütfen bir ürün seçin.", 400)
    if order.status != 'created' or order.listing.status != 'matched':
        return _render_shop(order, "Bu sipariş daha önce ödenmiş veya kapanmış.", 409)
    payment_ref = None
    if paycell.is_enabled() and request.form.get('mode') != 'sample':
        try:
            payment_ref = paycell.pay_test(product.price_kurus)
        except paycell.PaycellError as exc:
            current_app.logger.warning("Paycell test ödemesi yapılamadı: %s", exc)
            return _render_checkout(
                order, product,
                "Paycell test ortamı şu an cevap vermedi. Yeniden deneyin veya örnek ekranla devam edin.", 502,
            )
    if not mark_paid(order, product, payment_ref):
        db.session.rollback()
        return _render_shop(_own_order(code), "Bu sipariş daha önce ödenmiş veya kapanmış.", 409)
    _log('shop_order_paid', order,
         f"{'Paycell test ödemesi' if payment_ref else 'Örnek ödeme'} yapıldı ({order.code}).")
    db.session.commit()
    return redirect(url_for('shipments.shop_view', code=order.code))


# --- Paket etiketi (gönderen bağışçı ve yönetici) ---


@shipment_pages_bp.route('/paket-etiketi/<code>', methods=['GET'])
@login_required
def package_label(code):
    """Paketin üzerine yapıştırılacak etiket: yalnızca kod ve karekod, alıcı bilgisi yok."""
    if not codes_enabled():
        abort(404)
    shipment = find_shipment(code)
    sender_id = None
    if shipment is not None:
        listing = shipment.listing
        sender_id = listing.matched_donor_id if listing.listing_type == 'need' else listing.created_by
    allowed = shipment is not None and shipment.opens_address and (
        g.current_user.role == 'admin' or (shipment.source == 'donor' and g.current_user.id == sender_id)
    )
    if not allowed:
        abort(404)
    link = url_for('pages.admin_view', kod=shipment.code, _external=True)
    qr = segno.make(link, error="m").svg_data_uri(scale=6, border=2, light="#fff")
    return _no_store(render_template(
        'label.html', code=shipment.code, qr=qr, branch_open=branch_is_open(g.current_user)
    ))


# --- Deneme kargo şubesi: gerçek firmanın bildirimlerini elle göndermek için ---


def _render_branch(code='', shipment=None, error=None, status=200):
    """Alıcıya ait hiçbir bilgi şablona verilmez."""
    return _no_store(render_template(
        'branch.html',
        code=shipment.code if shipment else code,
        status=shipment.status if shipment else None,
        unpaid=bool(shipment) and shipment.source == 'shop' and shipment.status == 'created',
        error=error,
    ), status)


@shipment_pages_bp.route('/deneme-kargo', methods=['GET', 'POST'])
@rate_limit("demo_branch", "DEMO_BRANCH_RATE_LIMIT", "DEMO_BRANCH_RATE_WINDOW_SECONDS", 60, 60)
def demo_branch():
    """Kargo görevlisinin ekranı: kodu girilen paket için firmanın göndereceği bildirimi işler."""
    if not branch_is_open(get_current_user()):
        abort(404)
    code = (request.values.get('kod') or '').strip()[:20]
    shipment = find_shipment(code)
    if request.method == 'GET':
        if code and shipment is None:
            return _render_branch(code, error="Bu kodla bir paket yok. Kodu etiketteki gibi yazın.", status=404)
        return _render_branch(code, shipment)

    event = request.form.get('event')
    if shipment is None or event not in CARRIER_EVENTS:
        return _render_branch(code, error="Bu kodla bir paket yok. Kodu etiketteki gibi yazın.", status=404)
    result = apply_carrier_event(shipment.code, event, 'deneme kargo şubesi')
    db.session.commit()
    if result == 'rejected':
        return _render_branch(code, find_shipment(code), "Bu paket şu an kargoya verilemez.", 409)
    return redirect(url_for('shipments.demo_branch', kod=shipment.code))
