"""İlan şikâyeti: kim gönderebilir, kim görür, yöneticinin kararı ve ilgililere haber verilmesi."""
import pytest

from app import db
from app.models import AuditLog, Complaint, Listing, Notification
from app.services.complaints import REASONS
from tests.test_shipping import _buy, _own, _pay, env  # noqa: F401 (env bir pytest fikstürüdür)


def _complain(env, who="donor", reason="money", detail="", listing_id=None):  # noqa: F811
    return env["c"][who].post(f"/api/listings/{listing_id or env['need']}/complaint",
                              json={"reason": reason, "detail": detail})


def _queue(env):  # noqa: F811
    return env["c"]["admin"].get("/api/listings/admin/complaints").get_json()["listings"]


def _dismiss(env, ids):  # noqa: F811
    return env["c"]["admin"].post(f"/api/listings/admin/listings/{env['need']}/complaints/dismiss",
                                  json={"complaint_ids": ids})


def _remove(env, **body):  # noqa: F811
    response = env["c"]["admin"].delete(f"/api/listings/admin/listings/{env['need']}", json=body)
    db.session.expire_all()
    return response


def _told(env, who):  # noqa: F811
    return [n.text for n in Notification.query.filter_by(user_id=env["ids"][who]).order_by(Notification.id)]


def _seen(env, who):  # noqa: F811
    return next(l for l in env["c"][who].get("/api/listings").get_json() if l["id"] == env["need"])


# --- Gönderme ---


def test_member_complains_once_and_listing_stays(env):  # noqa: F811
    response = _complain(env, detail="Benden para istedi.")
    assert response.status_code == 201
    assert _complain(env).status_code == 409
    assert _complain(env, "donor2", "fake").status_code == 201
    assert Complaint.query.count() == 2
    assert _seen(env, "donor")["complained"] is True and _seen(env, "donor")["status"] == "open"


def test_owner_is_not_told_who_complained_or_that_anyone_did(env):  # noqa: F811
    before = _seen(env, "disabled")
    _complain(env, detail="gizli açıklama")
    assert _seen(env, "disabled") == before
    assert _told(env, "disabled") == []
    assert "complained" not in env["app"].test_client().get("/api/listings").get_data(as_text=True)
    for who in ("disabled", "donor"):
        assert env["c"][who].get("/api/listings/admin/complaints").status_code == 403
        assert env["c"][who].post(f"/api/listings/admin/listings/{env['need']}/complaints/dismiss",
                                  json={"complaint_ids": [1]}).status_code == 403


def test_who_cannot_complain(env):  # noqa: F811
    assert env["app"].test_client().post(f"/api/listings/{env['need']}/complaint", json={}).status_code == 401
    assert _complain(env, "disabled").status_code == 400
    assert _complain(env, "admin").status_code == 403
    assert _complain(env, listing_id=9999).status_code == 404
    # Yayında olmayan ihtiyaç ilanının varlığı da belli edilmez
    db.session.get(Listing, env["need"]).approval_status = "pending_verification"
    db.session.commit()
    assert _complain(env).status_code == 404
    assert Complaint.query.count() == 0


@pytest.mark.parametrize("reason,detail", [("", ""), ("bilinmeyen", "x"), ("other", "  "), ("money", "a" * 501)])
def test_invalid_complaints(env, reason, detail):  # noqa: F811
    assert _complain(env, reason=reason, detail=detail).status_code == 400


def test_complaints_are_rate_limited(env):  # noqa: F811
    env["app"].config["COMPLAINT_RATE_LIMIT"] = 2
    assert [_complain(env).status_code for _ in range(3)] == [201, 409, 429]


# --- Yöneticinin kararı ---


def test_admin_sees_complaints_grouped_by_listing(env):  # noqa: F811
    _complain(env, detail="Benden para istedi.")
    _complain(env, "donor2", "fake")
    (item,) = _queue(env)
    assert item["listing_id"] == env["need"] and item["title"] == "Tekerlekli sandalye"
    assert [c["reason_label"] for c in item["complaints"]] == [REASONS["money"], REASONS["fake"]]
    assert item["complaints"][0]["detail"] == "Benden para istedi." and item["complaints"][0]["user_name"] == "donor"
    page = env["c"]["admin"].get("/admin").get_data(as_text=True)
    assert "panel-complaints" in page and REASONS["unsafe"] in page


def test_dismissing_keeps_the_listing_and_erases_the_text(env):  # noqa: F811
    _complain(env, detail="Benden para istedi.")
    seen = [c["id"] for c in _queue(env)[0]["complaints"]]
    _complain(env, "donor2")  # Yönetici ekrana bakarken geldi; görmediği şikâyet kapanmaz
    assert _dismiss(env, seen).status_code == 200
    db.session.expire_all()
    assert [c["user_name"] for c in _queue(env)[0]["complaints"]] == ["donor2"]
    closed = db.session.get(Complaint, seen[0])
    assert closed.status == "dismissed" and closed.detail is None
    assert "kaldırmayı gerektiren bir durum bulmadık" in _told(env, "donor")[0]
    assert _told(env, "disabled") == [] and _told(env, "donor2") == []
    assert _complain(env).status_code == 409
    assert _dismiss(env, seen).status_code == 409
    assert [_dismiss(env, bad).status_code for bad in (None, "1", ["1"], [True])] == [400] * 4
    assert AuditLog.query.filter_by(action="complaints_dismissed").count() == 1


def test_removing_tells_owner_the_reason_and_thanks_the_complainer(env):  # noqa: F811
    _complain(env, detail="Benden para istedi.")
    assert _remove(env, reason="money").status_code == 200
    assert db.session.get(Listing, env["need"]) is None and Complaint.query.count() == 0
    (owner_text,) = _told(env, "disabled")
    assert REASONS["money"] in owner_text and "şikâyet" not in owner_text.lower() and "donor" not in owner_text
    assert "ilan kaldırıldı" in _told(env, "donor")[0]
    assert REASONS["money"] in AuditLog.query.filter_by(action="listing_removed").one().details
    assert _queue(env) == []


def test_removing_a_matched_listing_stops_the_package(env):  # noqa: F811
    _own(env)
    _complain(env, "donor2")
    assert _remove(env, reason="other").status_code == 200
    assert "Paketi göndermeyin" in _told(env, "donor")[-1]
    assert "Neden" not in _told(env, "disabled")[-1]


def test_complained_listing_with_a_paid_package_stays(env):  # noqa: F811
    _pay(env, _buy(env))
    _complain(env, "donor2")
    before = _told(env, "disabled")
    assert _remove(env, reason="fake").status_code == 409
    assert Complaint.query.count() == 1 and _told(env, "disabled") == before


# --- Silinen kayıtlar ---


def test_complaints_go_with_the_listing_and_the_member(env):  # noqa: F811
    _complain(env)
    _complain(env, "donor2")
    admin = env["c"]["admin"]
    assert admin.delete(f"/api/listings/admin/users/{env['ids']['donor']}").status_code == 200
    assert [c.user_id for c in Complaint.query] == [env["ids"]["donor2"]]
    assert env["c"]["disabled"].delete(f"/api/listings/{env['need']}").status_code == 200
    assert Complaint.query.count() == 0
