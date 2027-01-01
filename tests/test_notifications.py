"""Bildirimlerin doğru kişiye gitmesi, SMS'te kişisel bilgi olmaması ve Mesaj Üssü gönderimi testleri."""
import json
from datetime import datetime, timedelta

import pytest

from app import create_app, db
from app.models import Listing, Notification, User, VerificationApplication
from app.models.report import utc_now
from app.services import notifications, sms
from app.services.notifications import SMS_TEXTS, notify, send_pending_sms, sms_text
from app.services.report_service import purge_expired_reports
from tests.test_shipping import (  # noqa: F401 (env bir pytest fikstürüdür)
    WANTED, _buy, _close, _config, _own, _pay, _step, env,
)

REAL = {"MESAJ_USSU_USERNAME": "5320000000", "MESAJ_USSU_PASSWORD": "gizli-parola", "MESAJ_USSU_SENDER": "UMUTBAGI"}
NOON = datetime(2026, 3, 10, 9, 0)  # Türkiye'de 12.00


@pytest.fixture
def ctx(env):  # noqa: F811
    env["app"].config["SMS_DEMO_ENABLED"] = True
    for index, key in enumerate(("disabled", "donor", "donor2")):
        user = db.session.get(User, env["ids"][key])
        user.phone = user.login_phone = f"0532 000 00 0{index}"
        user.phone_verified_at = utc_now()
    db.session.commit()
    return env


def _kinds(ctx, who):
    db.session.expire_all()
    return [n.kind for n in Notification.query.filter_by(user_id=ctx["ids"][who]).order_by(Notification.id)]


def _add(ctx, who="disabled", kind="package_shipped", created_at=NOON):
    notification = notify(ctx["ids"][who], kind, "deneme")
    notification.created_at = created_at
    db.session.commit()
    return notification.id


# --- Kime, ne zaman ---


def test_own_item_delivery_tells_each_side_only_what_concerns_them(ctx):
    code = _own(ctx)
    _step(ctx, code, "picked_up")
    _step(ctx, code, "arrived")
    _close(ctx)
    assert _kinds(ctx, "disabled") == ["need_claimed", "package_shipped", "package_arrived"]
    assert _kinds(ctx, "donor") == ["package_received"]
    assert _kinds(ctx, "donor2") == _kinds(ctx, "admin") == []


def test_buyer_learns_when_the_shop_ships(ctx):
    code = _buy(ctx)
    _pay(ctx, code)
    _step(ctx, code, "picked_up")
    assert _kinds(ctx, "donor") == ["package_shipped"]


def test_suggestion_and_request_are_announced(ctx):
    created = ctx["c"]["donor"].post("/api/listings", json={
        "title": "Tekerlekli sandalye", "description": "Temiz", "category": "Medikal", "listing_type": "donation",
        "device": "wheelchair", "specs": {**WANTED, "capacity": 100},
    }).get_json()["listing"]
    assert _kinds(ctx, "disabled") == ["donation_offered"]
    accepted = ctx["c"]["disabled"].post(
        f"/api/listings/{ctx['need']}/suggestion", json={"donation_id": created["id"], "accept": True})
    assert accepted.status_code == 200
    assert _kinds(ctx, "donor") == ["donation_requested"]


@pytest.mark.parametrize("who,url,body,told", [
    ("donor", "cancel", {}, "disabled"), ("disabled", "decline-match", {"donor_id": None}, "donor"),
])
def test_other_side_is_told_when_a_match_ends(ctx, who, url, body, told):
    _own(ctx)
    if "donor_id" in body:
        body = {"donor_id": ctx["ids"]["donor"]}
    before = {key: len(_kinds(ctx, key)) for key in ("donor", "disabled")}
    assert ctx["c"][who].post(f"/api/listings/{ctx['need']}/{url}", json=body).status_code == 200
    assert _kinds(ctx, told)[-1] == "match_ended"
    assert len(_kinds(ctx, who)) == before[who]


def test_expired_claim_tells_both_sides(ctx):
    _own(ctx)
    purge_expired_reports(now=utc_now() + timedelta(hours=73))
    assert _kinds(ctx, "donor")[-1] == _kinds(ctx, "disabled")[-1] == "match_ended"


@pytest.mark.parametrize("result", ["verified", "unverified", "insufficient_document"])
def test_report_decision_is_announced(ctx, result, monkeypatch):
    application = VerificationApplication(user_id=ctx["ids"]["donor2"], consent_record_id=_consent(ctx),
                                          verification_channel="barcode")
    db.session.add(application)
    db.session.commit()
    monkeypatch.setattr("app.routes.documents.decrypt_extracted_fields", lambda value: {"tc_no": "10000000146"})
    response = ctx["c"]["admin"].post(f"/api/admin/document-applications/{application.id}/review",
                                      json={"result": result, "verification_method": "e-Devlet"})
    assert response.status_code == 200, response.get_json()
    assert _kinds(ctx, "donor2") == ["application_decided"]


def _consent(ctx):
    from app.privacy import add_consent_record
    record = add_consent_record(ctx["ids"]["donor2"], "test", "metin")
    db.session.flush()
    return record.id


def test_rolled_back_event_leaves_no_notification(ctx):
    notify(ctx["ids"]["donor"], "package_shipped", "x")
    db.session.rollback()
    assert Notification.query.count() == 0


# --- Gizlilik ---


def test_sms_never_names_the_item_or_the_person(ctx):
    need = db.session.get(Listing, ctx["need"])
    code = _own(ctx)
    _step(ctx, code, "picked_up")
    forbidden = (need.title, need.contact_address, need.contact_phone, code, "engel", "rapor", "sağlık", "sandalye")
    assert Notification.query.count() == 2
    for notification in Notification.query:
        assert need.title in notification.text and notification.sms_status == "preview"
    for kind in SMS_TEXTS:
        text = sms_text(kind)
        assert text.startswith("Umut Bağı: ") and len(text) <= 155
        assert not any(word.lower() in text.lower() for word in forbidden)


def test_sms_only_goes_to_a_verified_number_that_wants_it(ctx):
    user = db.session.get(User, ctx["ids"]["disabled"])
    assert notify(user.id, "package_shipped", "x").sms_status == "preview"
    user.sms_enabled = False
    assert notify(user.id, "package_shipped", "x").sms_status == "none"
    user.sms_enabled, user.phone_verified_at = True, None
    assert notify(user.id, "package_shipped", "x").sms_status == "none"
    ctx["app"].config["SMS_DEMO_ENABLED"] = False
    user.phone_verified_at = utc_now()
    assert notify(user.id, "package_shipped", "x").sms_status == "none"
    assert notify(ctx["ids"]["admin"], "package_shipped", "x") is None


# --- Sayfa ---


def test_page_shows_own_notifications_once_as_new(ctx):
    _own(ctx)
    client = ctx["c"]["disabled"]
    assert client.get("/api/auth/me").get_json()["user"]["unread_notifications"] == 1
    page = client.get("/bildirimler")
    html = page.get_data(as_text=True)
    assert "Bir bağışçı ihtiyacınızı üstlendi" in html and ">Yeni<" in html
    assert "SMS gitmez" in html and sms_text("need_claimed") in html
    assert page.headers["Cache-Control"] == "no-store"
    assert ">Yeni<" not in client.get("/bildirimler").get_data(as_text=True)
    assert client.get("/api/auth/me").get_json()["user"]["unread_notifications"] == 0
    assert "üstlendi" not in ctx["c"]["donor"].get("/bildirimler").get_data(as_text=True)
    assert ctx["app"].test_client().get("/bildirimler").status_code == 302


def test_sms_can_be_switched_off_and_on(ctx):
    client = ctx["c"]["disabled"]
    client.post("/bildirimler/tercih", data={"sms": "off"})
    assert "SMS kapalı" in client.get("/bildirimler").get_data(as_text=True)
    client.post("/bildirimler/tercih", data={"sms": "on"})
    db.session.expire_all()
    assert db.session.get(User, ctx["ids"]["disabled"]).sms_enabled is True
    ctx["app"].config["CSRF_ENABLED"] = True
    assert client.post("/bildirimler/tercih", data={"sms": "off"}).status_code == 403


def test_old_notifications_and_deleted_users_leave_nothing(ctx):
    _add(ctx, created_at=utc_now() - timedelta(days=91))
    _add(ctx, who="donor2", created_at=utc_now())
    purge_expired_reports()
    assert [n.user_id for n in Notification.query] == [ctx["ids"]["donor2"]]
    assert ctx["c"]["admin"].delete(f"/api/listings/admin/users/{ctx['ids']['donor2']}").status_code == 200
    assert Notification.query.count() == 0


# --- Mesaj Üssü ---


@pytest.fixture
def gateway(ctx, monkeypatch):
    ctx["app"].config.update(REAL)
    calls, answers = [], {"login": {"token": "belirtec"}, "send": {"responseCode": "200"}}

    def fake_post(path, payload, token=None):
        calls.append((path, payload, token))
        answer = answers["login" if path == "/login" else "send"]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(sms, "_post", fake_post)
    return {"calls": calls, "answers": answers}


def _status(notification_id):
    db.session.expire_all()
    return db.session.get(Notification, notification_id).sms_status


def test_pending_sms_is_sent_once(ctx, gateway):
    first = _add(ctx)
    assert _status(first) == "pending"
    assert send_pending_sms(now=NOON) == 1 and send_pending_sms(now=NOON) == 0
    assert _status(first) == "sent"
    login, send = gateway["calls"]
    assert login[1] == {"username": "5320000000", "password": "gizli-parola"}
    assert send[2] == "belirtec" and send[1]["receivers"] == [905320000000] and send[1]["sender"] == "UMUTBAGI"
    assert send[1]["messageText"] == sms_text("package_shipped")


def test_nobody_is_woken_at_night(ctx, gateway):
    night = datetime(2026, 3, 10, 22, 0)  # Türkiye'de 01.00
    waiting = _add(ctx, created_at=night)
    assert send_pending_sms(now=night) == 0 and gateway["calls"] == []
    assert send_pending_sms(now=night + timedelta(hours=8)) == 1
    assert _status(waiting) == "sent"


def test_outage_waits_but_uncertain_sending_is_not_repeated(ctx, gateway):
    waiting = _add(ctx)
    gateway["answers"]["login"] = sms.SmsError("kapalı")
    assert send_pending_sms(now=NOON) == 0 and _status(waiting) == "pending"
    # Gönderim sırasında bağlantı koparsa mesaj gitmiş olabilir; ikinci kez gönderilmez
    gateway["answers"].update(login={"token": "b"}, send=sms.SmsError("koptu"))
    assert send_pending_sms(now=NOON) == 0 and _status(waiting) == "failed"
    gateway["answers"]["send"] = {"responseCode": "200"}
    assert send_pending_sms(now=NOON) == 0


@pytest.mark.parametrize("answer", [{"responseCode": "401"}, {}])
def test_refused_message_is_marked_failed(ctx, gateway, answer):
    gateway["answers"]["send"] = answer
    refused = _add(ctx)
    send_pending_sms(now=NOON)
    assert _status(refused) == "failed"


def test_late_news_and_changed_mind_are_not_sent(ctx, gateway):
    old = _add(ctx, created_at=NOON - timedelta(hours=25))
    changed = _add(ctx, who="donor")
    db.session.get(User, ctx["ids"]["donor"]).sms_enabled = False
    db.session.commit()
    assert send_pending_sms(now=NOON) == 0
    assert _status(old) == _status(changed) == "none"


def test_nothing_leaves_the_server_in_the_demo(ctx, monkeypatch):
    monkeypatch.setattr(sms.urllib.request, "urlopen", lambda *a, **k: pytest.fail("istek gönderildi"))
    _add(ctx)
    assert send_pending_sms(now=NOON) == 0
    result = ctx["app"].test_cli_runner().invoke(args=["send-sms", "--watch"])
    assert result.exit_code == 0 and "ayarlı değil" in result.output


def test_logs_and_errors_do_not_contain_the_number(ctx, gateway, caplog):
    gateway["answers"]["send"] = {"responseCode": "500"}
    _add(ctx)
    send_pending_sms(now=NOON)
    assert "bildirim #" in caplog.text and "532000" not in caplog.text and "0532" not in caplog.text


def test_half_configured_service_is_refused(tmp_path):
    with pytest.raises(RuntimeError, match="MESAJ_USSU_SENDER"):
        create_app(_config(tmp_path / "s.db", MESAJ_USSU_USERNAME="a", MESAJ_USSU_PASSWORD="b"))


def test_unknown_kind_is_a_programming_error(ctx):
    with pytest.raises(ValueError):
        notifications.notify(ctx["ids"]["donor"], "bilinmeyen", "x")
    assert json.dumps(SMS_TEXTS)


# --- Bildirime tıklayınca doğru sayfa açılır ---


def _links(ctx, who):
    page = ctx["c"][who].get("/bildirimler").get_data(as_text=True)
    return [part.split('"')[0] for part in page.split('notification-link" href="')[1:]]


def test_notifications_open_the_related_page(ctx):
    need = ctx["need"]
    code = _own(ctx)
    ctx["c"]["donor"].post(f"/api/messages/{need}", json={"body": "Merhaba"})
    _step(ctx, code, "picked_up")
    card = f"/listings-view#listing-{need}"
    assert _links(ctx, "disabled") == [card, f"/mesajlar/{need}", card]
    assert "Paketi gör" in ctx["c"]["disabled"].get("/bildirimler").get_data(as_text=True)


def test_links_of_other_kinds_and_old_notifications(ctx):
    user_id = ctx["ids"]["donor"]
    for kind in ("application_decided", "donation_offered", "phone_released", "message_received", "need_claimed",
                 "listing_removed"):
        notify(user_id, kind, "x")  # İlanı yazılmamış eski bildirim
    db.session.commit()
    assert _links(ctx, "donor") == [
        "/listings-view", "/mesajlar", "/hesabim", "/listings-view#suggestion-box", "/listings-view#verification-banner",
    ]


def test_link_never_leads_to_a_page_the_person_cannot_open(ctx):
    _own(ctx)
    ctx["c"]["donor"].post(f"/api/messages/{ctx['need']}", json={"body": "Merhaba"})
    ctx["c"]["donor"].post(f"/api/listings/{ctx['need']}/cancel", json={})
    assert f"/mesajlar/{ctx['need']}" not in _links(ctx, "disabled")
    assert all(ctx["c"]["disabled"].get(link.split("#")[0]).status_code == 200 for link in _links(ctx, "disabled"))


def test_notification_survives_when_its_listing_is_deleted(ctx):
    notify(ctx["ids"]["donor2"], "match_ended", "x", ctx["need"])
    db.session.commit()
    ctx["c"]["disabled"].delete(f"/api/listings/{ctx['need']}")
    assert _links(ctx, "donor2") == ["/listings-view"]
