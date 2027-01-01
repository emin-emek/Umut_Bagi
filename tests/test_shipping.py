"""Adresi gizli paket: cihaz soruları, "Elimde var", "Üstlen", yönetici adımları ve bağışçıya sızıntı denetimleri."""
import json
import re
from datetime import timedelta
from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from app import create_app, db, ensure_schema_columns
from app.models import Listing, Shipment, User
from app.models.report import AuditLog, utc_now
from app.security import create_user_session
from app.services import paycell
from app.services.device_specs import form_schema, parse_specs
from app.services.matching import DEVICE_TYPES
from app.services.report_service import purge_expired_reports
from app.services.shipping import normalize_code, products_for

PHONE = "05321112233"
ADDRESS = "Gizli Sokak 1"
NAME = "Ayşe Gizlisoyad"
WANTED = {"power": "manuel", "size": "yetiskin", "folding": "evet"}
FITTING = {"power": "manuel", "size": "yetiskin", "width": "46", "capacity": "110", "folding": "evet"}
CHAIR = "sandalye-manuel-45"


def _config(path, **extra):
    return {
        "TESTING": True,
        "SECRET_KEY": "shipping-test-secret-key-12345",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{path}",
        "REPORT_ENCRYPTION_KEY": Fernet.generate_key().decode(),
        "CSRF_ENABLED": False,
        "DEMO_SHOP_ENABLED": True,
        "PAYCELL_TEST_ENABLED": False,
        "EVREN_API_KEY": None,
        **extra,
    }


@pytest.fixture
def env(tmp_path):
    app = create_app(_config(tmp_path / "s.db", REPORT_STORAGE_DIR=str(tmp_path / "enc")))
    with app.app_context():
        db.create_all()
        ids = {}
        for key, role in (("disabled", "disabled"), ("donor", "donor"), ("donor2", "donor"), ("admin", "admin")):
            user = User(name=NAME if key == "disabled" else key, email=f"{key}@example.com", role=role,
                        is_verified=role in ("admin", "disabled"), password_hash="x")
            db.session.add(user)
            db.session.flush()
            ids[key] = user.id
        need = Listing(
            title="Tekerlekli sandalye", description="Dışarı çıkmak için", category="Medikal", listing_type="need",
            approval_status="approved", contact_phone=PHONE, contact_address=ADDRESS, created_by=ids["disabled"],
            device="wheelchair", specs=json.dumps(WANTED),
        )
        db.session.add(need)
        db.session.commit()
        need_id = need.id

        def client(key):
            c = app.test_client()
            token = create_user_session(ids[key])
            with c.session_transaction() as sess:
                sess.update(sid=token, user_id=ids[key], csrf_token="t")
            return c

        yield {"app": app, "ids": ids, "need": need_id, "c": {k: client(k) for k in ids}}
        db.session.remove()
        db.engine.dispose()


def _claim(env, who="donor", **payload):
    return env["c"][who].post(f"/api/listings/{env['need']}/match", json=payload)


def _own(env, who="donor", specs=None):
    resp = _claim(env, who, method="own", specs=FITTING if specs is None else specs)
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["listing"]["shipment"]["code"]


def _buy(env):
    resp = _claim(env, method="buy")
    assert resp.status_code == 200, resp.get_json()
    return resp.get_json()["shop_url"].rsplit("/", 1)[1]


def _pay(env, code, who="donor", product=CHAIR, **extra):
    return env["c"][who].post(f"/deneme-magaza/{code}/ode", data={"product": product, **extra})


def _listing_id(code):
    db.session.expire_all()
    return Shipment.query.filter_by(code=code).one().listing_id


def _open(env, code, who="admin"):
    return env["c"][who].post(f"/api/listings/admin/listings/{_listing_id(code)}/recipient")


def _step(env, code, step, who="admin"):
    return env["c"][who].post(f"/api/listings/admin/listings/{_listing_id(code)}/shipment", json={"step": step})


def _close(env, who="disabled"):
    return env["c"][who].post(f"/api/listings/{env['need']}/close", json={})


def _view(env, who, listing_id=None):
    db.session.expire_all()
    listings = env["c"][who].get("/api/listings").get_json()
    return next((l for l in listings if l["id"] == (listing_id or env["need"])), None)


def _shipment():
    db.session.expire_all()
    return Shipment.query.one()


def _assert_no_secrets(text):
    for secret in (PHONE, ADDRESS, "Gizlisoyad"):
        assert secret not in text


# --- Uçtan uca ---


def test_own_item_flow_opens_address_only_for_the_admin(env):
    donor = env["c"]["donor"]
    code = _own(env)
    assert re.fullmatch(r"UB-[2-9A-HJKMNP-Z]{8}", code)

    def donor_sees():
        return donor.get("/api/listings").get_data(as_text=True)

    _assert_no_secrets(donor_sees())
    label = donor.get(f"/paket-etiketi/{code}").get_data(as_text=True)
    assert code in label
    _assert_no_secrets(label)

    # Yönetici paketi koduyla görür; adres ayrı bir istekle, kayda geçerek açılır
    listed = env["c"]["admin"].get("/api/listings/admin/data").get_data(as_text=True)
    assert code in listed and ADDRESS not in listed
    assert f'value="{code}"' in env["c"]["admin"].get(f"/admin?kod={code}").get_data(as_text=True)
    opened = _open(env, code)
    assert opened.get_json() == {"name": NAME, "phone": PHONE, "address": ADDRESS}
    assert opened.headers["Cache-Control"] == "no-store"
    log = AuditLog.query.filter_by(action="recipient_address_viewed").one()
    assert log.actor_user_id == env["ids"]["admin"] and ADDRESS not in log.details

    assert _close(env).status_code == 409  # Kargoya verilmeden adres silinemez
    assert _step(env, code, "picked_up").status_code == 200
    assert _view(env, "donor")["shipment"]["status"] == "in_transit"
    assert _open(env, code).get_json()["address"] == ADDRESS
    assert _step(env, code, "arrived").status_code == 200
    after = _open(env, code)
    assert after.status_code == 409
    _assert_no_secrets(after.get_data(as_text=True))

    _assert_no_secrets(donor_sees())
    assert _close(env, "donor").status_code == 403
    assert _close(env).status_code == 200
    need = db.session.get(Listing, env["need"])
    assert need.contact_address is None and _shipment().status == "delivered"
    assert _view(env, "donor")["shipment"]["status"] == "delivered"


def test_buy_flow_hides_recipient_from_donor(env):
    donor = env["c"]["donor"]
    code = _buy(env)
    shop = donor.get(f"/deneme-magaza/{code}").get_data(as_text=True)
    assert "Manuel tekerlekli sandalye, katlanır, 45 cm" in shop
    assert "Akülü" not in shop and "Çocuk" not in shop
    checkout = donor.get(f"/deneme-magaza/{code}/odeme?product={CHAIR}").get_data(as_text=True)
    assert "8.500 TL" in checkout and not re.search(r'<input[^>]+type="(text|tel|number|password)"', checkout)
    _assert_no_secrets(shop + checkout)
    # Ödenmeden adres açılamaz ve paket ilerletilemez
    assert _open(env, code).status_code == 409 and _step(env, code, "picked_up").status_code == 409

    assert _pay(env, code).status_code == 302
    label = env["c"]["admin"].get(f"/paket-etiketi/{code}").get_data(as_text=True)
    assert code in label
    _assert_no_secrets(label)
    assert donor.get(f"/paket-etiketi/{code}").status_code == 404
    assert _open(env, code).get_json()["address"] == ADDRESS
    assert _step(env, code, "picked_up").status_code == 200 and _step(env, code, "arrived").status_code == 200
    _assert_no_secrets(donor.get(f"/deneme-magaza/{code}").get_data(as_text=True))
    assert _close(env).status_code == 200


def test_donation_request_also_gets_a_hidden_code(env):
    donation = Listing(title="Tekerlekli sandalye", description="Temiz", category="Medikal", listing_type="donation",
                       approval_status="approved", created_by=env["ids"]["donor"], device="wheelchair",
                       specs=json.dumps({**WANTED, "capacity": 100}), max_weight_kg=100)
    db.session.add(donation)
    db.session.commit()
    resp = env["c"]["disabled"].post(f"/api/listings/{env['need']}/suggestion",
                                     json={"donation_id": donation.id, "accept": True})
    assert resp.status_code == 200
    code = _view(env, "donor", donation.id)["shipment"]["code"]
    assert "code" not in _view(env, "disabled", donation.id)["shipment"]
    _assert_no_secrets(env["c"]["donor"].get("/api/listings").get_data(as_text=True))
    assert env["c"]["donor"].get(f"/paket-etiketi/{code}").status_code == 200
    assert _open(env, code).get_json()["address"] == ADDRESS
    assert _step(env, code, "picked_up").status_code == 200
    assert env["c"]["disabled"].post(f"/api/listings/{donation.id}/close", json={}).status_code == 200
    db.session.expire_all()
    assert db.session.get(Listing, env["need"]).status == "closed"


# --- Uygunluk ---


@pytest.mark.parametrize("change,message", [
    ({"power": "akulu"}, "akülü mü manuel mi"),
    ({"size": "cocuk"}, "boyu"),
    ({"folding": "hayir"}, "katlanması"),
])
def test_unfit_own_item_is_refused(env, change, message):
    resp = _claim(env, method="own", specs={**FITTING, **change})
    text = resp.get_json()["error"]
    assert resp.status_code == 409 and message in text
    assert _view(env, "donor")["status"] == "open"


def test_own_item_questions_must_be_answered(env):
    resp = _claim(env, method="own", specs={**FITTING, "folding": ""})
    assert resp.status_code == 400 and "Katlanıyor mu?" in resp.get_json()["error"]
    assert _claim(env, method="own", specs={**FITTING, "width": "abc"}).status_code == 400
    assert _claim(env, method="ucakla").status_code == 400
    assert _claim(env, method="own", specs="[]").status_code == 400
    assert Shipment.query.count() == 0


def test_need_owner_is_never_asked_for_weight_or_width(env):
    schema = form_schema(DEVICE_TYPES)
    for device in schema.values():
        for field in device["fields"]:
            assert field["donor_only"] == (field["key"] in ("width", "capacity")) == (field["need"] == "")
    # Eski bir istemci gönderse de saklanmaz
    created = env["c"]["disabled"].post("/api/listings", data={
        "title": "Sandalye", "description": "d", "category": "Medikal", "listing_type": "need", "city": "Ankara",
        "contact_phone": PHONE, "contact_address": ADDRESS,
        "device": "wheelchair", "specs": json.dumps({"power": "manuel", "width": 45, "capacity": 87})}).get_json()
    assert db.session.get(Listing, created["listing"]["id"]).spec_values == {"power": "manuel"}


def test_measurements_in_old_needs_are_deleted_on_upgrade(env):
    need = db.session.get(Listing, env["need"])
    need.specs = json.dumps({**WANTED, "width": 45, "capacity": 87})
    db.session.commit()
    ensure_schema_columns(env["app"])
    db.session.expire_all()
    assert db.session.get(Listing, env["need"]).spec_values == WANTED


def test_donor_describes_measurements_and_recipient_sees_them(env):
    assert _view(env, "donor")["own_questions"] == ["power", "size", "width", "capacity", "folding"]
    assert _claim(env, method="own", specs={**FITTING, "capacity": ""}).status_code == 200
    item = _view(env, "disabled")["shipment"]["item"]
    assert "Oturma genişliği 46 cm" in item and "taşıma sınırı bilinmiyor" in item


def test_listings_are_created_with_device_answers(env):
    form = {"title": "Tekerlekli sandalye", "description": "Temiz", "category": "Medikal", "device": "wheelchair",
            "specs": json.dumps({**FITTING, "extra": "x"}), "listing_type": "donation"}
    donor = env["c"]["donor"]
    body = donor.post("/api/listings", data=form).get_json()
    assert body["matching_need_count"] == 1
    assert body["listing"]["specs"][-2:] == ["En fazla 110 kg taşır", "Katlanır"]
    assert db.session.get(Listing, body["listing"]["id"]).max_weight_kg == 110
    suggestion = env["c"]["disabled"].get("/api/listings/suggestions").get_json()[0]
    assert suggestion["warnings"] == [] and "Oturma genişliği 46 cm" in suggestion["reasons"]

    for bad in ({"device": "roket"}, {"specs": "{"}, {"specs": '{"width": "5"}'}, {"specs": '{"power": "buharli"}'}):
        assert donor.post("/api/listings", data={**form, **bad}).status_code == 400
    # Akülü sandalye, manuel isteyene önerilmez
    powered = donor.post("/api/listings", data={**form, "specs": json.dumps({**FITTING, "power": "akulu"})}).get_json()
    assert powered["matching_need_count"] == 0


def test_need_without_matching_product_cannot_be_bought(env):
    need = db.session.get(Listing, env["need"])
    need.specs = json.dumps({**WANTED, "power": "akulu", "size": "cocuk"})
    db.session.commit()
    assert _view(env, "donor")["can_buy"] is False
    assert _claim(env, method="buy").status_code == 409
    assert products_for(Listing(title="Yardım arıyorum", description="Bir şey lazım")) == []


# --- Yetki ve kötüye kullanım ---


def test_code_is_useless_to_everyone_but_the_admin(env):
    code = _own(env)
    for who in ("donor", "donor2", "disabled"):
        resp = _open(env, code, who)
        assert resp.status_code == 403
        _assert_no_secrets(resp.get_data(as_text=True))
        assert _step(env, code, "picked_up", who).status_code == 403
    for who in ("donor2", "disabled"):
        assert env["c"][who].get(f"/paket-etiketi/{code}").status_code == 404
    assert "shipment" not in _view(env, "donor2")
    assert code not in env["c"]["disabled"].get("/api/listings").get_data(as_text=True)


def test_there_are_only_three_kinds_of_accounts(env):
    for role in ("partner", "courier"):
        db.session.add(User(name="x", email=f"{role}@example.com", role=role))
        with pytest.raises(Exception):
            db.session.commit()
        db.session.rollback()


def test_shop_page_belongs_to_the_buyer(env):
    code = _buy(env)
    assert env["c"]["donor2"].get(f"/deneme-magaza/{code}").status_code == 404
    assert _pay(env, code, who="donor2").status_code == 404
    assert _pay(env, code, product="sandalye-akulu-45").status_code == 400  # ihtiyaca uymayan ürün
    assert _pay(env, code).status_code == 302
    assert _pay(env, code).status_code == 409


@pytest.mark.parametrize("source", ["donor", "shop"])
def test_nobody_can_break_a_package_on_its_way(env, source):
    if source == "shop":
        code = _buy(env)
        _pay(env, code)
    else:
        _step(env, _own(env), "picked_up")
    url, admin = f"/api/listings/{env['need']}", env["c"]["admin"]
    assert env["c"]["donor"].post(f"{url}/cancel").status_code == 409
    decline = env["c"]["disabled"].post(f"{url}/decline-match", json={"donor_id": env["ids"]["donor"]})
    assert decline.status_code == 409
    assert env["c"]["disabled"].delete(url).status_code == 409
    assert admin.post(f"/api/listings/admin/listings/{env['need']}/reset").status_code == 409
    assert admin.delete(f"/api/listings/admin/listings/{env['need']}").status_code == 409
    for key in ("donor", "disabled"):
        assert admin.delete(f"/api/listings/admin/users/{env['ids'][key]}").status_code == 409


def test_recipient_can_refuse_and_the_old_code_dies(env):
    code = _own(env)
    assert _view(env, "disabled")["shipment"]["item"].startswith("Manuel, Yetişkin boyu, Oturma genişliği 46 cm")
    decline = env["c"]["disabled"].post(f"/api/listings/{env['need']}/decline-match",
                                        json={"donor_id": env["ids"]["donor"]})
    assert decline.status_code == 200
    assert _view(env, "admin").get("shipment") is None
    assert _claim(env, method="own", specs=FITTING).status_code == 403
    assert _own(env, "donor2") != code


def test_donor_can_give_up_and_choose_again(env):
    first = _own(env)
    assert env["c"]["donor"].post(f"/api/listings/{env['need']}/cancel").status_code == 200
    assert _buy(env) != first
    assert env["c"]["admin"].delete(f"/api/listings/admin/users/{env['ids']['donor']}").status_code == 200
    assert Shipment.query.count() == 0 and _view(env, "donor2")["status"] == "open"


def test_paid_order_can_be_cancelled_only_before_shipping(env):
    code = _buy(env)
    assert _step(env, code, "cancel").status_code == 409
    _pay(env, code)
    assert _step(env, code, "cancel", "donor").status_code == 403
    assert _step(env, code, "cancel").status_code == 200
    assert _view(env, "donor2")["status"] == "open"
    code = _buy(env)
    _pay(env, code)
    _step(env, code, "picked_up")
    assert _step(env, code, "cancel").status_code == 409


def test_steps_cannot_be_repeated_or_skipped(env):
    code = _own(env)
    assert _step(env, code, "arrived").status_code == 409
    assert _step(env, code, "picked_up").status_code == 200
    assert _step(env, code, "picked_up").status_code == 409
    assert _step(env, code, "kayip").status_code == 400
    cargo = env["c"]["admin"].post(f"/api/listings/admin/listings/{env['need']}/cargo",
                                   json={"company": "PTT Kargo", "code": "KP-12345"})
    assert cargo.status_code == 409


def test_forgotten_confirmation_closes_and_erases_the_address(env):
    code = _own(env)
    _step(env, code, "picked_up")
    _step(env, code, "arrived")
    purge_expired_reports(now=utc_now() + timedelta(hours=71))
    assert _view(env, "disabled")["status"] == "matched"
    purge_expired_reports(now=utc_now() + timedelta(hours=73))
    db.session.expire_all()
    need = db.session.get(Listing, env["need"])
    assert (need.status, need.contact_address, need.shipment.status) == ("closed", None, "delivered")


def test_without_the_demo_shop_the_admin_cargo_queue_is_used(env):
    env["app"].config["DEMO_SHOP_ENABLED"] = False
    assert _view(env, "donor")["can_buy"] is False
    assert _claim(env, method="buy").status_code == 409
    assert _claim(env, method="own", specs=FITTING).status_code == 200
    assert Shipment.query.count() == 0 and _view(env, "admin")["needs_cargo_code"] is True
    assert "cargo-search" not in env["c"]["admin"].get("/admin").get_data(as_text=True).split("<script")[0]


def test_matches_left_without_a_code_get_one_at_startup(env):
    env["app"].config["DEMO_SHOP_ENABLED"] = False
    assert _claim(env, method="own", specs=FITTING).status_code == 200
    with_company_code = Listing(
        title="Baston", description="d", category="Medikal", listing_type="donation", status="matched",
        created_by=env["ids"]["donor"], matched_donor_id=env["ids"]["disabled"],
        cargo_company="PTT Kargo", cargo_code="KP123456",
    )
    db.session.add(with_company_code)
    db.session.commit()

    # Kodlu gönderim kapalıyken kodu yönetici girer
    ensure_schema_columns(env["app"])
    assert Shipment.query.count() == 0

    env["app"].config["DEMO_SHOP_ENABLED"] = True
    ensure_schema_columns(env["app"])
    code = _shipment().code
    assert _listing_id(code) == env["need"]
    assert _view(env, "admin")["needs_cargo_code"] is False
    assert _view(env, "donor")["shipment"]["code"] == code

    # Yeniden başlatma kodu değiştirmez; paket normal akışla ilerler
    ensure_schema_columns(env["app"])
    assert _shipment().code == code
    assert _open(env, code).get_json()["address"] == ADDRESS
    assert _step(env, code, "picked_up").status_code == 200


def test_forms_require_csrf_token(env):
    code = _buy(env)
    env["app"].config["CSRF_ENABLED"] = True
    assert _pay(env, code).status_code == 403
    page = env["c"]["donor"].get(f"/deneme-magaza/{code}/odeme?product={CHAIR}").get_data(as_text=True)
    assert 'name="csrf_token" value="t"' in page


# --- Paycell test ortamı ---


@pytest.fixture
def paycell_calls(env, monkeypatch):
    """Ağa çıkmadan Paycell test servisini taklit eder ve gönderilenleri toplar."""
    env["app"].config["PAYCELL_TEST_ENABLED"] = True
    calls = []

    def fake_post(url, payload):
        calls.append((url, payload))
        if url == paycell.TOKEN_URL:
            tid = payload["header"]["transactionId"]
            return {
                "header": {"responseCode": "0", "responseDateTime": "20261223180505315", "transactionId": tid},
                "cardToken": "tok-1",
                "hashData": paycell._sign(tid, "20261223180505315", "0", "tok-1"),
            }
        return {"responseHeader": {"responseCode": "0", "responseDescription": "Success"}, "orderId": "ISLEM-42"}

    monkeypatch.setattr(paycell, "_post", fake_post)
    return calls


def test_paycell_test_payment_sends_no_personal_data(env, paycell_calls):
    code = _buy(env)
    donor = env["c"]["donor"]
    page = donor.get(f"/deneme-magaza/{code}/odeme?product={CHAIR}").get_data(as_text=True)
    assert "gerçek para çekilmez" in page and paycell.TEST_CARD["number"] not in page
    assert _pay(env, code).status_code == 302
    assert "ISLEM-42" in donor.get(f"/deneme-magaza/{code}").get_data(as_text=True)
    (_, _), (_, sale) = paycell_calls
    assert sale["amount"] == "850000" and sale["cardToken"] == "tok-1"
    _assert_no_secrets(str(paycell_calls))
    assert code not in str(paycell_calls)
    assert _pay(env, code).status_code == 409 and len(paycell_calls) == 2  # ikinci kez Paycell'e gidilmez


def test_paycell_failure_leaves_order_unpaid_and_offers_sample(env, monkeypatch, paycell_calls):
    code = _buy(env)

    def broken(*_):
        raise paycell.PaycellError("zaman aşımı")

    monkeypatch.setattr(paycell, "_post", broken)
    resp = _pay(env, code)
    assert resp.status_code == 502 and "Örnek ekranla devam et" in resp.get_data(as_text=True)
    assert _shipment().status == "created"
    assert _pay(env, code, mode="sample").status_code == 302
    assert _shipment().payment_ref is None


@pytest.mark.parametrize("reply", [
    {"header": {"responseCode": "0", "responseDateTime": "1"}, "cardToken": "sahte", "hashData": "yanlis"},
    {"header": {"responseCode": "2023", "responseDescription": "Application is invalid"}},
    {},
])
def test_paycell_bad_replies_are_rejected(env, monkeypatch, reply):
    monkeypatch.setattr(paycell, "_post", lambda *_: reply)
    with pytest.raises(paycell.PaycellError):
        paycell.pay_test(100)


def test_paycell_only_knows_test_servers():
    source = Path(paycell.__file__).read_text(encoding="utf-8")
    hosts = set(re.findall(r"https://([a-z0-9.-]*turkcell\.com\.tr)", source))
    assert hosts == {"omccstb.turkcell.com.tr", "tpay-test.turkcell.com.tr"}


# --- Küçük kurallar ve şema ---


def test_shop_and_paycell_test_are_on_unless_switched_off(monkeypatch):
    for value, expected in ((None, True), ("false", False)):
        for name in ("DEMO_SHOP_ENABLED", "PAYCELL_TEST_ENABLED"):
            monkeypatch.delenv(name) if value is None else monkeypatch.setenv(name, value)
        app = create_app({"TESTING": True, "SECRET_KEY": "x" * 32})
        assert app.config["DEMO_SHOP_ENABLED"] is expected and app.config["PAYCELL_TEST_ENABLED"] is expected


def test_codes_and_answers_are_normalized():
    assert normalize_code(" ub 7k4m9p2x ") == "UB-7K4M9P2X"
    assert normalize_code("UB-0000") is None and normalize_code(None) is None
    assert parse_specs("wheelchair", {"width": True, "power": None}) == ({}, None)
    assert parse_specs("tablet", {"width": "45"}) == ({}, None)
