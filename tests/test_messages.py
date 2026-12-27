"""Mesajlaşma: kim yazabilir, ne yazılamaz, kapatma, şikâyet, saklama süresi ve ilgililere haber verilmesi."""
from datetime import timedelta

import pytest

from app import db
from app.models import AuditLog, Conversation, Listing, Message, Notification
from app.models.report import utc_now
from app.services.messages import decide_report, has_contact_info
from app.services.report_service import purge_expired_reports
from tests.test_shipping import ADDRESS, PHONE, _buy, _own, _step, env  # noqa: F401 (env bir pytest fikstürüdür)


def _send(env, who, body="Merhaba, eşyayı hazırlıyorum."):  # noqa: F811
    return env["c"][who].post(f"/api/messages/{env['need']}", json={"body": body})


def _read(env, who, after=0):  # noqa: F811
    return env["c"][who].get(f"/api/messages/{env['need']}?after={after}")


def _state(env, who, closed):  # noqa: F811
    return env["c"][who].post(f"/api/messages/{env['need']}/state", json={"closed": closed})


def _report(env, who="disabled", reason="money"):  # noqa: F811
    return env["c"][who].post(f"/api/messages/{env['need']}/report", json={"reason": reason})


def _told(env, who, kind="message_received"):  # noqa: F811
    return Notification.query.filter_by(user_id=env["ids"][who], kind=kind).count()


def _unread(env, who):  # noqa: F811
    return env["c"][who].get("/api/auth/me").get_json()["user"]["unread_messages"]


# --- Kim yazabilir ---


def test_only_matched_people_can_talk(env):  # noqa: F811
    assert _send(env, "donor").status_code == 404  # Henüz eşleşme yok
    _own(env)
    assert _send(env, "donor").status_code == 201
    assert _send(env, "disabled", "Çok teşekkür ederim.").status_code == 201
    for who in ("donor2", "admin"):
        assert _send(env, who).status_code == 404 and _read(env, who).status_code == 404
        assert _state(env, who, True).status_code == 404 and _report(env, who).status_code == 404
        assert env["c"][who].get(f"/mesajlar/{env['need']}").status_code == 404
    assert env["app"].test_client().get(f"/api/messages/{env['need']}").status_code == 401
    assert Conversation.query.count() == 1


def test_messages_are_marked_read_and_counted(env):  # noqa: F811
    _own(env)
    _send(env, "donor", "Bir")
    _send(env, "donor", "İki")
    assert _unread(env, "disabled") == 2 and _unread(env, "donor") == 0
    assert _told(env, "disabled") == 1  # Okunmamış mesajı varken yeniden haber verilmez
    body = _read(env, "disabled").get_json()
    assert [(m["body"], m["mine"]) for m in body["messages"]] == [("Bir", False), ("İki", False)]
    assert _unread(env, "disabled") == 0
    _send(env, "donor", "Üç")
    assert _told(env, "disabled") == 2
    newer = _read(env, "disabled", after=body["messages"][-1]["id"]).get_json()["messages"]
    assert [m["body"] for m in newer] == ["Üç"]
    assert _read(env, "donor").get_json()["messages"][0]["mine"] is True


def test_nothing_private_reaches_the_other_side(env):  # noqa: F811
    _own(env)
    _send(env, "disabled")
    donor = env["c"]["donor"]
    text = "".join(donor.get(url).get_data(as_text=True)
                   for url in (f"/api/messages/{env['need']}", f"/mesajlar/{env['need']}", "/mesajlar"))
    recipient = db.session.get(Listing, env["need"]).creator
    assert PHONE not in text and ADDRESS not in text and recipient.name not in text
    assert "sender" not in donor.get(f"/api/messages/{env['need']}").get_data(as_text=True)


def test_message_text_is_escaped_on_the_list_page(env):  # noqa: F811
    _own(env)
    _send(env, "donor", "<b>merhaba</b>")
    page = env["c"]["disabled"].get("/mesajlar").get_data(as_text=True)
    assert "<b>merhaba" not in page and "&lt;b&gt;merhaba" in page


def test_conversation_ends_with_the_match(env):  # noqa: F811
    _own(env)
    _send(env, "donor")
    assert env["c"]["donor"].post(f"/api/listings/{env['need']}/cancel", json={}).status_code == 200
    for who in ("donor", "disabled"):
        assert _read(env, who).status_code == 404
    assert _unread(env, "disabled") == 0  # Açılamayan konuşma sayılmaz
    # Yeni bağışçı önceki konuşmayı görmez
    assert _own(env, "donor2") is not None
    assert _read(env, "donor2").get_json()["messages"] == []


def test_delivered_conversation_is_read_only(env):  # noqa: F811
    code = _own(env)
    _send(env, "donor")
    _step(env, code, "picked_up")
    assert env["c"]["disabled"].post(f"/api/listings/{env['need']}/close", json={}).status_code == 200
    body = _read(env, "disabled").get_json()
    assert len(body["messages"]) == 1 and "tamamlandı" in body["closed_text"]
    assert _send(env, "disabled").status_code == 409


def test_shop_buyer_can_ask_before_paying(env):  # noqa: F811
    code = _buy(env)
    assert f"/mesajlar/{env['need']}" in env["c"]["donor"].get(f"/deneme-magaza/{code}").get_data(as_text=True)
    assert _send(env, "donor").status_code == 201


# --- Ne yazılamaz ---


@pytest.mark.parametrize("text", [
    "Beni ara 0532 123 45 67", "0 5 3 2 - 1 2 3 - 4 5 6 7", "+90 (532) 1234567", "TR12 0001 0000 0000 1234 5678 90",
    "numaram sıfır beş yüz otuz iki yüz yirmi üç kırk beş altmış yedi", "ayse@ornek.com", "ayse gmail com",
    "https://ornek.com/odeme", "www.ornek.net", "ornek.com adresine bak",
    "Umut Mah. 5. Sok. No: 3 Konak", "Lale Caddesi numara 12 daire 4",
])
def test_contact_info_is_refused(env, text):  # noqa: F811
    assert has_contact_info(text)
    _own(env)
    response = _send(env, "donor", text)
    assert response.status_code == 400 and "adres yazmayın" in response.get_json()["error"]
    assert Message.query.count() == 0


@pytest.mark.parametrize("text", [
    "Paketi yarın kargoya vereceğim, 2-3 güne gelir.", "Oturma genişliği 45 cm, 120 kilo taşıyor.",
    "Kargo kodu UB-7K4M9P2X, 24.12.2026 günü verdim.", "Pil numarası 312 mi 675 mi?", "Sokakta da kullanabilirsiniz.",
    "Eşya temiz, kat yerlerinde 2 çizik var.", "Teşekkür ederim. Çok sevindim!",
])
def test_ordinary_messages_pass(text):
    assert not has_contact_info(text)


def test_empty_and_long_messages_are_refused(env):  # noqa: F811
    _own(env)
    assert _send(env, "donor", "   ").status_code == 400
    assert _send(env, "donor", "a" * 501).status_code == 400
    assert _send(env, "donor", "a" * 500).status_code == 201


def test_sending_is_rate_limited(env):  # noqa: F811
    env["app"].config["MESSAGE_RATE_LIMIT"] = 2
    _own(env)
    assert [_send(env, "donor").status_code for _ in range(3)] == [201, 201, 429]


# --- Kapatma ve şikâyet ---


def test_either_side_can_close_and_only_the_closer_reopens(env):  # noqa: F811
    _own(env)
    _send(env, "donor")
    assert _state(env, "disabled", True).get_json()["can_reopen"] is True
    assert _send(env, "donor").status_code == 409 and _send(env, "disabled").status_code == 409
    assert _state(env, "donor", False).status_code == 409
    # Karşı taraf da kapatmaya çalışırsa açma hakkı ona geçmez
    _state(env, "donor", True)
    assert _state(env, "donor", False).status_code == 409
    assert _state(env, "disabled", False).status_code == 200
    assert _send(env, "donor").status_code == 201


def test_admin_reads_only_reported_conversations_and_it_is_logged(env):  # noqa: F811
    _own(env)
    _send(env, "donor", "Önce para gönder.")
    admin = env["c"]["admin"]
    conversation_id = Conversation.query.one().id
    detail = f"/api/messages/admin/reports/{conversation_id}"
    assert admin.get("/api/messages/admin/reports").get_json()["reports"] == []
    assert admin.get(detail).status_code == 404

    assert _report(env, reason="yok").status_code == 400
    assert _report(env).status_code == 200 and _report(env).status_code == 409
    assert _send(env, "donor").status_code == 409
    assert _state(env, "disabled", False).status_code == 409  # İnceleme sürerken açılmaz
    listed = admin.get("/api/messages/admin/reports")
    assert listed.get_json()["reports"][0]["reason"] == "Para istiyor"
    assert "Önce para" not in listed.get_data(as_text=True)
    assert AuditLog.query.filter_by(action="messages_viewed").count() == 0
    assert admin.get(detail).get_json()["messages"][0]["body"] == "Önce para gönder."
    assert AuditLog.query.filter_by(action="messages_viewed").count() == 1
    for who in ("donor", "disabled"):
        assert env["c"][who].get(detail).status_code == 403
        assert env["c"][who].post(f"{detail}/decide", json={"reopen": True}).status_code == 403


@pytest.mark.parametrize("reopen,expected", [(True, 201), (False, 409)])
def test_admin_decision(env, reopen, expected):  # noqa: F811
    _own(env)
    _send(env, "donor")
    _report(env)
    url = f"/api/messages/admin/reports/{Conversation.query.one().id}"
    assert env["c"]["admin"].post(f"{url}/decide", json={"reopen": reopen}).status_code == 200
    assert env["c"]["admin"].post(f"{url}/decide", json={"reopen": reopen}).status_code == 409
    assert env["c"]["admin"].get(url).status_code == 404  # Karardan sonra yeniden okunamaz
    assert _send(env, "donor").status_code == expected
    assert _told(env, "disabled", "complaint_decided") == 1 and _told(env, "donor", "complaint_decided") == 0


# --- Silme ---


def test_old_messages_are_deleted_but_a_report_under_review_stays(env):  # noqa: F811
    _own(env)
    _send(env, "donor")
    _report(env)
    later = utc_now() + timedelta(days=31)
    purge_expired_reports(later)
    assert Message.query.count() == 1
    decide_report(Conversation.query.one(), reopen=False)  # 31 gün sonra yöneticinin oturumu da bitmiştir
    db.session.commit()
    purge_expired_reports(later)
    assert Message.query.count() == 0


def test_messages_go_with_the_listing_and_the_account(env):  # noqa: F811
    _own(env)
    _send(env, "donor")
    assert env["c"]["admin"].delete(f"/api/listings/admin/users/{env['ids']['donor']}").status_code == 200
    assert Message.query.count() == 0 and Conversation.query.count() == 0
    _own(env, "donor2")
    _send(env, "donor2")
    assert env["c"]["admin"].delete(f"/api/listings/admin/listings/{env['need']}", json={}).status_code == 200
    assert Message.query.count() == 0 and Conversation.query.count() == 0
