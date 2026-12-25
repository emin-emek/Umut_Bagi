"""Hesabım sayfası: bilgi değiştirme, teslimat adresinin ilanlara yansıması ve hesabın silinmesi."""
import pytest

from app import db
from app.models import AuditLog, ConsentRecord, Listing, Notification, Shipment, User, UserSession
from app.models.report import utc_now
from tests.test_shipping import _buy, _own, _pay, _step, env  # noqa: F401 (env bir pytest fikstürüdür)

PASSWORD = "GucluParola123!"
NEW_ADDRESS = "Yeni Mah. 7. Sok. No: 4, Bornova/İzmir"


@pytest.fixture
def ctx(env):  # noqa: F811
    for index, key in enumerate(("disabled", "donor", "donor2")):
        user = db.session.get(User, env["ids"][key])
        user.phone = user.login_phone = f"0532 000 00 0{index}"
        user.phone_verified_at = utc_now()
        user.set_password(PASSWORD)
    owner = db.session.get(User, env["ids"]["disabled"])
    need = db.session.get(Listing, env["need"])
    owner.address, need.contact_phone, need.contact_address = "Eski Mah. No: 1, Konak/İzmir", "05320000000", "Eski Mah. No: 1, Konak/İzmir"
    db.session.commit()
    return env


def _put(ctx, who="disabled", **data):
    response = ctx["c"][who].put("/api/auth/profile", json=data)
    db.session.expire_all()
    return response


def _delete(ctx, who="disabled", **data):
    response = ctx["c"][who].delete("/api/auth/account", json={"confirm": True, "current_password": PASSWORD, **data})
    db.session.expire_all()
    return response


def _need(ctx):
    return db.session.get(Listing, ctx["need"])


def _told(ctx, who):
    return [n.text for n in Notification.query.filter_by(user_id=ctx["ids"][who], kind="match_ended")]


# --- Bilgiler ---


def test_name_is_locked_once_the_report_is_approved(ctx):
    assert _put(ctx, name="Başka Biri").status_code == 409
    owner = db.session.get(User, ctx["ids"]["disabled"])
    assert _put(ctx, name=owner.name, address=NEW_ADDRESS).status_code == 200
    db.session.get(User, ctx["ids"]["disabled"]).is_verified = False
    db.session.commit()
    assert _put(ctx, name="Düzeltilmiş Ad").get_json()["user"]["name"] == "Düzeltilmiş Ad"
    assert _put(ctx, name="  ").status_code == 400


def test_donor_address_is_not_stored(ctx):
    assert _put(ctx, "donor", name="Yeni Bağışçı", address=NEW_ADDRESS).get_json()["user"]["address"] is None


def test_new_address_and_phone_reach_the_open_listing_and_waiting_package(ctx):
    _put(ctx, address=NEW_ADDRESS)
    assert _need(ctx).contact_address == NEW_ADDRESS
    _own(ctx)
    response = _put(ctx, phone="0532 000 00 09", current_password=PASSWORD)
    assert response.status_code == 200 and "eski" not in response.get_json()["message"]
    assert _need(ctx).contact_phone == "0532 000 00 09" and _need(ctx).contact_address == NEW_ADDRESS


def test_sent_package_and_listing_specific_address_stay(ctx):
    code = _own(ctx)
    _step(ctx, code, "picked_up")
    old = _need(ctx).contact_address
    assert "eski bilgilerinizle" in _put(ctx, address=NEW_ADDRESS).get_json()["message"]
    assert _need(ctx).contact_address == old

    _need(ctx).contact_address = "Annemin evi, 3. Cad. No: 8, Buca/İzmir"
    db.session.commit()
    assert "eski" not in _put(ctx, address="Üçüncü Mah. No: 9, Konak/İzmir").get_json()["message"]
    assert _need(ctx).contact_address.startswith("Annemin evi")


def test_login_number_needs_the_password_and_loses_its_verified_mark(ctx):
    assert _put(ctx, phone="0532 000 00 09").status_code == 403
    assert _put(ctx, phone="0532 000 00 09", current_password="yanlis").status_code == 403
    assert _put(ctx, phone="0532 000 00 01", current_password=PASSWORD).status_code == 400
    assert db.session.get(User, ctx["ids"]["disabled"]).login_phone == "0532 000 00 00"
    # Aynı numara farklı yazılırsa değişiklik sayılmaz
    assert _put(ctx, phone="+90 532 000 0000").get_json()["user"]["phone_verified"] is True
    assert _put(ctx, phone="0532 000 00 09", current_password=PASSWORD).get_json()["user"]["phone_verified"] is False
    assert AuditLog.query.filter_by(action="phone_changed").count() == 1


def test_password_guessing_is_limited(ctx):
    ctx["app"].config["LOGIN_RATE_LIMIT"] = 3
    codes = [_delete(ctx, current_password="yanlis").status_code for _ in range(4)]
    assert codes == [403, 403, 403, 429]
    assert db.session.get(User, ctx["ids"]["disabled"]) is not None


# --- Silme ---


def test_account_is_deleted_with_everything_personal(ctx):
    user_id = ctx["ids"]["disabled"]
    code = _own(ctx)
    assert code and _delete(ctx).status_code == 200
    assert db.session.get(User, user_id) is None and _need(ctx) is None
    for model in (ConsentRecord, UserSession, Notification):
        assert model.query.filter_by(user_id=user_id).count() == 0
    assert Shipment.query.count() == 0
    entry = AuditLog.query.filter_by(action="user_deleted").one()
    assert entry.actor_user_id is None and "kendisi" in entry.details
    assert _told(ctx, "donor") and "Paketi göndermeyin" in _told(ctx, "donor")[0]
    assert ctx["c"]["disabled"].get("/api/auth/me").status_code == 401


def test_deleting_donor_reopens_the_need_and_tells_its_owner(ctx):
    _own(ctx)
    assert _delete(ctx, "donor").status_code == 200
    need = _need(ctx)
    assert need.status == "open" and need.matched_donor_id is None and need.shipment is None
    assert len(_told(ctx, "disabled")) == 1


@pytest.mark.parametrize("who", ["disabled", "donor"])
def test_account_stays_while_a_package_is_on_the_way(ctx, who):
    code = _buy(ctx)
    _pay(ctx, code)
    assert _delete(ctx, who).status_code == 409
    assert "Yolda olan bir paketiniz var" in ctx["c"][who].get("/hesabim").get_data(as_text=True)
    assert db.session.get(User, ctx["ids"][who]) is not None


def test_deletion_needs_confirmation_and_password(ctx):
    assert _delete(ctx, confirm=False).status_code == 400
    assert _delete(ctx, current_password=None).status_code == 403
    assert _delete(ctx, "admin").status_code == 403
    db.session.get(User, ctx["ids"]["donor2"]).email = "demo_donor@umutbagi.local"
    db.session.commit()
    assert _delete(ctx, "donor2").status_code == 403
    assert "örnek hesap" in ctx["c"]["donor2"].get("/hesabim").get_data(as_text=True)
    assert User.query.count() == len(ctx["ids"])


def test_account_without_a_password_is_deleted_with_confirmation(ctx):
    db.session.get(User, ctx["ids"]["donor2"]).password_hash = None
    db.session.commit()
    assert "account-delete-password" not in ctx["c"]["donor2"].get("/hesabim").get_data(as_text=True)
    assert _delete(ctx, "donor2", current_password=None).status_code == 200


# --- Sayfa ---


def test_page_belongs_to_its_member(ctx):
    page = ctx["c"]["disabled"].get("/hesabim")
    html = page.get_data(as_text=True)
    assert "Eski Mah. No: 1" in html and "readonly" in html and page.headers["Cache-Control"] == "no-store"
    donor = ctx["c"]["donor"].get("/hesabim").get_data(as_text=True)
    assert "account-address" not in donor and "Eski Mah" not in donor
    assert ctx["c"]["admin"].get("/hesabim").headers["Location"].endswith("/admin")
    assert ctx["app"].test_client().get("/hesabim").status_code == 302
