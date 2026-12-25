"""Kargo firmasının bildirimleri ve deneme kargo şubesi testleri."""
import json
import time

import pytest

from app import create_app, db
from app.models import Listing, Shipment
from app.models.report import AuditLog
from app.routes.carrier import sign_carrier_event
from tests.test_shipping import (  # noqa: F401 (env bir pytest fikstürüdür)
    ADDRESS, _assert_no_secrets, _buy, _claim, _config, _open, _own, _pay, _shipment, _view, env,
)

SECRET = "kargo-test-anahtari-0123456789-abcdef"


@pytest.fixture
def carrier(env):  # noqa: F811
    env["app"].config["CARGO_WEBHOOK_SECRET"] = SECRET
    return env


def _send(env, code, event, secret=SECRET, at=None, body=None, **headers):  # noqa: F811
    """Firmanın sunucusu gibi çerezsiz ve CSRF belirteçsiz gönderir."""
    sent = json.dumps({"code": code, "event": event}).encode()
    stamp = str(int(time.time() if at is None else at))
    return env["app"].test_client().post(
        "/api/kargo/olay", data=sent if body is None else body, content_type="application/json",
        headers={"X-Kargo-Zaman": stamp, "X-Kargo-Imza": sign_carrier_event(secret, stamp, sent), **headers},
    )


def test_package_moves_by_itself_when_the_carrier_reports(carrier):
    code = _own(carrier)
    carrier["app"].config["CSRF_ENABLED"] = True

    assert _send(carrier, code, "picked_up").get_json() == {"result": "done"}
    for who in ("donor", "disabled"):
        shipment = _view(carrier, who)["shipment"]
        assert shipment["status"] == "in_transit" and shipment["picked_up_at"].endswith("Z")
    assert _send(carrier, code, "delivered").get_json() == {"result": "done"}
    assert _view(carrier, "disabled")["shipment"]["status"] == "arrived"

    # Yeniden veya geç gelen bildirim paketi geri götürmez ve kayıtları çoğaltmaz
    assert _send(carrier, code, "picked_up").get_json() == {"result": "unchanged"}
    assert _send(carrier, code, "delivered").get_json() == {"result": "unchanged"}
    assert _shipment().status == "arrived"
    logs = AuditLog.query.filter_by(actor_role="carrier").order_by(AuditLog.id).all()
    assert [log.action for log in logs] == ["shipment_picked_up", "shipment_arrived"]
    assert all(log.actor_user_id is None and code in log.details for log in logs)


def test_only_the_carrier_can_report(carrier):
    code = _own(carrier)
    now = time.time()
    forged = json.dumps({"code": code, "event": "delivered"}).encode()
    for response in (
        _send(carrier, code, "picked_up", secret="baska-bir-anahtar-0123456789-abcdef"),
        _send(carrier, code, "picked_up", body=forged),
        _send(carrier, code, "picked_up", at=now - 600),
        _send(carrier, code, "picked_up", at=now + 600),
        _send(carrier, code, "picked_up", **{"X-Kargo-Imza": ""}),
        _send(carrier, code, "picked_up", **{"X-Kargo-Imza": "ş"}),
        _send(carrier, code, "picked_up", **{"X-Kargo-Zaman": "dün"}),
        # Giriş yapmış yönetici de imzasız bildiremez
        carrier["c"]["admin"].post("/api/kargo/olay", json={"code": code, "event": "picked_up"}),
    ):
        assert response.status_code == 401
    assert _shipment().status == "created"

    carrier["app"].config["CARGO_WEBHOOK_SECRET"] = ""
    assert _send(carrier, code, "picked_up").status_code == 404


def test_bad_reports_are_refused(carrier):
    assert _send(carrier, "UB-22222222", "picked_up").status_code == 404
    code = _buy(carrier)
    assert _send(carrier, code, "kayip").status_code == 400
    assert _send(carrier, code, "picked_up").status_code == 409  # Ödenmemiş sipariş gönderilmez
    assert _send(carrier, code, "delivered").status_code == 409
    assert _shipment().status == "created"
    _pay(carrier, code)
    assert _send(carrier, code, "picked_up").status_code == 200


def test_delivery_report_covers_a_lost_pickup_report(carrier):
    code = _own(carrier)
    assert _open(carrier, code).get_json()["address"] == ADDRESS
    assert _send(carrier, code, "delivered").status_code == 200
    shipment = _shipment()
    assert shipment.status == "arrived" and shipment.picked_up_at and shipment.arrived_at
    assert _open(carrier, code).status_code == 409


def test_cancelled_package_code_is_dead(carrier):
    code = _own(carrier)
    assert carrier["c"]["donor"].post(f"/api/listings/{carrier['need']}/cancel").status_code == 200
    assert _send(carrier, code, "picked_up").status_code == 404
    assert db.session.get(Listing, carrier["need"]).status == "open"


def test_real_carrier_uses_codes_without_the_demo_shop(carrier):
    carrier["app"].config["DEMO_SHOP_ENABLED"] = False
    assert _claim(carrier, method="buy").status_code == 409
    code = _own(carrier)
    assert carrier["c"]["donor"].get(f"/paket-etiketi/{code}").status_code == 200
    page = carrier["c"]["admin"].get("/admin").get_data(as_text=True).split("<script")[0]
    assert "cargo-search" in page and "deneme kargo" not in page
    # Bilgileri firmaya yönetici ilettiği için bekleyen paketlerin hepsi listelenir
    assert "Takılan paketler" not in page and "firmaya iletin" in page
    assert carrier["c"]["admin"].get("/deneme-kargo").status_code == 404
    assert _send(carrier, code, "picked_up").status_code == 200


def test_short_secret_is_refused(tmp_path, monkeypatch):
    monkeypatch.setenv("CARGO_WEBHOOK_SECRET", "kisa")
    with pytest.raises(RuntimeError):
        create_app(_config(tmp_path / "k.db"))


def test_admin_sees_only_stuck_packages_in_the_demo(env):  # noqa: F811
    code = _own(env)
    html = env["c"]["admin"].get("/admin").get_data(as_text=True)
    page, script = html.split("<script", 1)
    assert "Takılan paketler" in page and "firmaya iletin" not in page
    assert "const ONLY_STUCK_PACKAGES = true;" in script
    # Gecikme bu tarihten sayılır; bağışçıya gönderilmez
    listing = next(l for l in env["c"]["admin"].get("/api/listings/admin/data").get_json()["listings"]
                   if l.get("shipment"))
    assert listing["shipment"]["code"] == code and listing["shipment"]["waiting_since"].endswith("Z")
    assert "waiting_since" not in _view(env, "donor")["shipment"]


# --- Deneme kargo şubesi ---


def test_demo_branch_moves_the_package_without_showing_the_recipient(env):  # noqa: F811
    code, admin = _own(env), env["c"]["admin"]
    for event, status in (("picked_up", "in_transit"), ("delivered", "arrived")):
        page = admin.get(f"/deneme-kargo?kod={code.lower()}").get_data(as_text=True)
        assert f'value="{event}"' in page
        _assert_no_secrets(page)
        assert admin.post("/deneme-kargo", data={"kod": code, "event": event}).status_code == 302
        assert _view(env, "disabled")["shipment"]["status"] == status
    assert 'name="event"' not in admin.get(f"/deneme-kargo?kod={code}").get_data(as_text=True)
    assert admin.get("/deneme-kargo?kod=UB-22222222").status_code == 404
    assert AuditLog.query.filter_by(actor_role="carrier").count() == 2


def test_demo_branch_refuses_unpaid_orders(env):  # noqa: F811
    code = _buy(env)
    assert 'name="event"' not in env["c"]["admin"].get(f"/deneme-kargo?kod={code}").get_data(as_text=True)
    assert env["c"]["admin"].post("/deneme-kargo", data={"kod": code, "event": "picked_up"}).status_code == 409


def test_donor_cannot_use_the_branch_to_fake_a_delivery(env, monkeypatch):  # noqa: F811
    env["app"].config["ENABLE_DEMO_LOGIN"] = False
    code = _own(env)
    guest = env["app"].test_client()

    def attempts():
        return [c.post("/deneme-kargo", data={"kod": code, "event": "delivered"}).status_code
                for c in (env["c"]["donor"], env["c"]["disabled"], guest)]

    assert attempts() == [404] * 3
    # Demo girişi yanlışlıkla açık kalmış canlı ortamda da kapalıdır
    env["app"].config["ENABLE_DEMO_LOGIN"] = True
    monkeypatch.setenv("FLASK_ENV", "production")
    assert attempts() == [404] * 3
    assert Shipment.query.one().status == "created"
    # Yerel denemede sunum kolay olsun diye herkes açabilir
    monkeypatch.setenv("FLASK_ENV", "development")
    assert guest.get(f"/deneme-kargo?kod={code}").status_code == 200


def test_demo_branch_requires_csrf_token(env):  # noqa: F811
    code = _own(env)
    env["app"].config["CSRF_ENABLED"] = True
    assert env["c"]["admin"].post("/deneme-kargo", data={"kod": code, "event": "picked_up"}).status_code == 403
    assert _shipment().status == "created"
