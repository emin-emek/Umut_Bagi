"""İlan düzenleme: kim düzenleyebilir, ne değişmez, süren bağış sorusu ve fotoğraf."""
import io
import json

import pytest
from PIL import Image

from app import db
from app.models import Listing, Notification
from app.models.report import utc_now
from tests.test_shipping import ADDRESS, PHONE, WANTED, _own, env  # noqa: F401 (env bir pytest fikstürüdür)

BASE = {
    "title": "Tekerlekli sandalye", "description": "Yeni açıklama", "category": "Medikal", "city": "İzmir",
    "district": "Konak", "contact_phone": PHONE, "contact_address": ADDRESS, "specs": json.dumps(WANTED),
}


def _edit(env, who, listing_id, **changes):  # noqa: F811
    return env["c"][who].put(f"/api/listings/{listing_id}", data={**BASE, **changes})


def _listing(listing_id):
    db.session.expire_all()
    return db.session.get(Listing, listing_id)


def _donation(env, **changes):  # noqa: F811
    data = {**BASE, "listing_type": "donation", "device": "wheelchair", **changes}
    response = env["c"]["donor"].post("/api/listings", data=data)
    assert response.status_code == 201, response.get_json()
    return response.get_json()["listing"]["id"]


def _photo(color="red"):
    buffer = io.BytesIO()
    Image.new("RGB", (40, 40), color).save(buffer, "PNG")
    buffer.seek(0)
    return buffer, "foto.png"


def _offered(env):  # noqa: F811
    return Notification.query.filter_by(user_id=env["ids"]["disabled"], kind="donation_offered").count()


def test_owner_edits_the_need(env):  # noqa: F811
    before = _listing(env["need"]).created_by
    response = _edit(env, "disabled", env["need"], contact_address="Yeni Sokak 2",
                     specs=json.dumps({"power": "akulu", "width": 45}))
    assert response.status_code == 200, response.get_json()
    need = _listing(env["need"])
    assert (need.description, need.city, need.contact_address) == ("Yeni açıklama", "İzmir", "Yeni Sokak 2")
    assert need.spec_values == {"power": "akulu"}  # Beden ölçüsü burada da saklanmaz
    assert (need.status, need.approval_status, need.created_by) == ("open", "approved", before)
    assert response.get_json()["listing"]["spec_values"] == {"power": "akulu"}


def test_others_cannot_edit(env):  # noqa: F811
    for who, status in (("donor", 403), ("admin", 403)):
        assert _edit(env, who, env["need"]).status_code == status
    _listing(env["need"]).approval_status = "pending_verification"
    db.session.commit()
    assert _edit(env, "donor", env["need"]).status_code == 404  # Göremediği ilanın varlığı da söylenmez
    assert _edit(env, "disabled", 999).status_code == 404
    assert env["app"].test_client().put(f"/api/listings/{env['need']}", data=BASE).status_code == 401
    assert _listing(env["need"]).description == "Dışarı çıkmak için"


def test_spec_answers_are_sent_only_to_the_owner(env):  # noqa: F811
    for who in ("donor", "admin"):
        row = env["c"][who].get("/api/listings").get_json()[0]
        assert "spec_values" not in row
    assert env["c"]["disabled"].get("/api/listings").get_json()[0]["spec_values"] == WANTED


def test_device_type_cannot_be_changed(env):  # noqa: F811
    assert _edit(env, "disabled", env["need"], device="hearing_battery", title="Pil").status_code == 200
    assert _listing(env["need"]).device == "wheelchair"


def test_matched_or_reserved_listing_cannot_be_edited(env):  # noqa: F811
    donation = _donation(env)
    _listing(env["need"]).fulfilled_by_id = donation
    db.session.commit()
    assert _edit(env, "disabled", env["need"]).status_code == 409
    _listing(env["need"]).fulfilled_by_id = None
    db.session.commit()
    _own(env)
    assert _edit(env, "disabled", env["need"]).status_code == 409


@pytest.mark.parametrize("changes", [
    {"title": ""}, {"description": "beni 0532 123 45 67 ara"}, {"title": "siktir git"}, {"contact_phone": "abc"},
    {"specs": json.dumps({"power": "yok"})},
])
def test_edit_follows_the_same_rules_as_a_new_listing(env, changes):  # noqa: F811
    assert _edit(env, "disabled", env["need"], **changes).status_code == 400
    assert _listing(env["need"]).description == "Dışarı çıkmak için"


def test_asked_person_is_told_when_the_donation_changes(env):  # noqa: F811
    donation = _donation(env)
    assert _listing(donation).offer_history == [env["need"]] and _offered(env) == 1
    assert _edit(env, "donor", donation).status_code == 200
    assert _listing(donation).offered_at is not None and _offered(env) == 2


def test_donation_that_no_longer_fits_is_released(env):  # noqa: F811
    donation = _donation(env)
    changed = json.dumps({**WANTED, "power": "akulu"})
    assert _edit(env, "donor", donation, specs=changed).status_code == 200
    assert _listing(donation).offered_at is None and _offered(env) == 1
    assert env["c"]["disabled"].get("/api/listings/suggestions").get_json() == []


def test_need_that_no_longer_fits_releases_the_donation(env):  # noqa: F811
    donation = _donation(env)
    _edit(env, "disabled", env["need"], specs=json.dumps({"power": "akulu"}))
    assert _listing(donation).offered_at is None


def test_corrected_donation_is_offered_to_a_waiting_need(env):  # noqa: F811
    donation = _donation(env, specs=json.dumps({**WANTED, "power": "akulu"}))
    assert _offered(env) == 0
    _edit(env, "donor", donation)
    assert _listing(donation).offer_history == [env["need"]] and _offered(env) == 1


def test_photo_can_be_kept_replaced_and_removed(env, tmp_path):  # noqa: F811
    env["app"].config["LISTING_UPLOAD_DIR"] = str(tmp_path / "images")
    donation = _donation(env, image=_photo())
    first = _listing(donation).image_url
    files = lambda: {item.name for item in (tmp_path / "images").iterdir()}  # noqa: E731
    _edit(env, "donor", donation)
    assert _listing(donation).image_url == first and len(files()) == 1
    _edit(env, "donor", donation, image=_photo("blue"))
    second = _listing(donation).image_url
    assert second != first and files() == {second.rsplit("/", 1)[1]}
    assert _edit(env, "donor", donation, image=(io.BytesIO(b"x"), "a.png")).status_code == 400
    assert _listing(donation).image_url == second
    _edit(env, "donor", donation, remove_image="1")
    assert _listing(donation).image_url is None and not files()


def test_listing_claimed_meanwhile_is_not_overwritten(env, monkeypatch):  # noqa: F811
    from app.routes import main

    def claim(*_):
        Listing.query.filter_by(id=env["need"]).update({"status": "matched", "match_requested_at": utc_now()})
        return None, None

    monkeypatch.setattr(main, "_save_listing_image", claim)
    assert _edit(env, "disabled", env["need"]).status_code == 409


def test_matched_people_see_each_others_short_name(env):  # noqa: F811
    from app.models import User

    db.session.get(User, env["ids"]["donor"]).name = "Mehmet Uzunsoyad"
    db.session.commit()
    _own(env)
    seen = {who: env["c"][who].get("/api/listings").get_json()[0] for who in ("disabled", "donor", "admin")}
    assert seen["disabled"]["matched_donor_name"] == "Mehmet U." and "Uzunsoyad" not in json.dumps(seen["disabled"])
    assert seen["donor"]["matched_donor_name"] == "Mehmet Uzunsoyad"
    assert seen["donor"]["creator_name"] == "Ayşe G."
    assert seen["admin"]["matched_donor_name"] == "Mehmet Uzunsoyad"
