"""Otomatik öneri: hangi bağışın kime, hangi gerekçeyle önerildiği ve Evet/Hayır cevabının etkisi."""
from datetime import timedelta
from types import SimpleNamespace

import pytest

from app import db
from app.models import Listing, User
from app.services.matching import check_suitability, detect_device
from app.services.report_service import purge_expired_reports
from tests.test_security_hardening import _get, _listing, env  # noqa: F401


def _ad(title, description="", city=None, max_weight_kg=None):
    return SimpleNamespace(title=title, description=description, city=city, max_weight_kg=max_weight_kg)


@pytest.mark.parametrize("title,expected", [
    ("Akülü Tekerlekli Sandalye", "wheelchair"),
    ("TEKERLEKLİ SANDALYE", "wheelchair"),
    ("Anneme tekerlekli sandalye lazım", "wheelchair"),
    ("akulu sandalye", "wheelchair"),
    ("Tekerlekli Sandalye Rampası", "ramp"),
    ("Banyo sandalyesi", "shower_chair"),
    ("İşitme Cihazı Pili", "hearing_battery"),
    ("İşitme cihazı", "hearing_aid"),
    ("Yürüteç", "walker"),
    ("Hasta yatağı", "hospital_bed"),
    ("Evde bakım için hasta yatağı", "hospital_bed"),
    ("Beyaz baston", "white_cane"),
    # Eşya olmayan veya anlaşılamayan ilanlarda tahmin yapılmaz
    ("Tekerlekli Sandalye Bakım Desteği", None),
    ("Tekerlekli sandalye aküsü", None),
    ("Ders Kitabı Seslendirme Desteği", None),
    ("Ofis sandalyesi", None),
    ("Yardım", None),
])
def test_device_detection(title, expected):
    device = detect_device(title)
    assert (device.key if device else None) == expected


def test_description_is_used_only_when_unambiguous():
    assert detect_device("Bağış", "Temiz bir yürüteç").key == "walker"
    assert detect_device("Bağış", "Yürüteç ve hasta yatağı") is None


def test_conflicting_products_are_never_suggested():
    powered = _ad("Akülü tekerlekli sandalye")
    assert check_suitability(powered, _ad("Manuel tekerlekli sandalye")) is None
    assert check_suitability(powered, _ad("Tekerlekli sandalye", "Akülü değil, elle itilir")) is None
    assert check_suitability(_ad("Manuel tekerlekli sandalye"), powered) is None
    assert check_suitability(powered, _ad("Hasta yatağı")) is None
    assert check_suitability(_ad("İşitme cihazı pili", "312 numara"), _ad("İşitme cihazı pili", "13 numara")) is None
    flexible = _ad("Tekerlekli sandalye", "Akülü ya da manuel fark etmez")
    assert check_suitability(flexible, powered) and check_suitability(flexible, _ad("Manuel tekerlekli sandalye"))


def test_reasons_and_unknowns_are_told():
    need = _ad("Katlanır akülü tekerlekli sandalye", city="İzmir")
    good = check_suitability(need, _ad("Akülü tekerlekli sandalye", "Katlanabilir", "izmir", 120))
    assert good.reasons == ["İstediğiniz gibi akülü", "Katlanabiliyor", "Sizinle aynı ilde: izmir",
                            "En fazla 120 kilo taşıyor"]
    assert good.warnings == []
    vague = check_suitability(need, _ad("Tekerlekli sandalye"))
    assert len(vague.warnings) == 3 and any("kilo" in w for w in vague.warnings)
    assert good.score > vague.score
    assert any("doktor" in w for w in check_suitability(_ad("Oksijen cihazı"), _ad("Oksijen konsantratörü")).warnings)


# --- Uçtan uca ---


@pytest.fixture
def match_env(env):  # noqa: F811
    User.query.filter_by(role="disabled").update({"is_verified": True})
    db.session.commit()
    env["need"] = _need(env, "ayse")
    env["donation"] = _donation(env)
    return env


def _set(listing_id, **values):
    Listing.query.filter_by(id=listing_id).update(values)
    db.session.commit()
    return listing_id


def _need(env, who, title="Tekerlekli sandalye lazım"):  # noqa: F811
    listing_id = _listing(env, who, "need", contact_phone="05321112233", contact_address="Gizli Sokak 5")
    return _set(listing_id, title=title)


def _donation(env, title="Tekerlekli sandalye"):  # noqa: F811
    return _set(_listing(env, "donor", "donation"), title=title)


def _answer(client, need, donation, accept):
    return client.post(f"/api/listings/{need}/suggestion", json={"donation_id": donation, "accept": accept})


def _suggested(client):
    return [(s["need_id"], s["donation"]["id"]) for s in client.get("/api/listings/suggestions").get_json()]


def test_yes_reserves_the_donation_without_any_form(match_env):
    ayse, donor = match_env["login"]("ayse"), match_env["login"]("donor")
    need, donation = match_env["need"], match_env["donation"]
    assert _suggested(ayse) == [(need, donation)]
    assert _answer(ayse, need, donation, True).status_code == 200

    row = _get(Listing, donation)
    assert (row.status, row.matched_donor_id, row.delivery_method) == ("matched", match_env["ids"]["ayse"], "cargo")
    assert row.claimer_address == "Gizli Sokak 5"
    # Bağışçı adresi görmez; bekleyen ihtiyaç başkasına görünmez ve üstlenilemez
    assert "Gizli Sokak" not in donor.get("/api/listings").get_data(as_text=True)
    assert need not in [item["id"] for item in donor.get("/api/listings").get_json()]
    assert donor.post(f"/api/listings/{need}/match", json={}).status_code == 400
    assert need in [item["id"] for item in ayse.get("/api/listings").get_json()]
    assert _suggested(ayse) == []

    assert ayse.post(f"/api/listings/{donation}/close").status_code == 200
    closed = _get(Listing, need)
    assert closed.status == "closed" and closed.contact_address is None


@pytest.mark.parametrize("undo", ["cancel", "reset", "delete_donation", "delete_donor"])
def test_need_returns_when_the_donation_falls_through(match_env, undo):
    ayse, admin = match_env["login"]("ayse"), match_env["login"]("admin")
    need, donation = match_env["need"], match_env["donation"]
    _answer(ayse, need, donation, True)
    resp = {
        "cancel": lambda: ayse.post(f"/api/listings/{donation}/cancel", json={}),
        "reset": lambda: admin.post(f"/api/listings/admin/listings/{donation}/reset"),
        "delete_donation": lambda: admin.delete(f"/api/listings/admin/listings/{donation}"),
        "delete_donor": lambda: admin.delete(f"/api/listings/admin/users/{match_env['ids']['donor']}"),
    }[undo]()
    assert resp.status_code == 200
    row = _get(Listing, need)
    assert (row.status, row.fulfilled_by_id, row.contact_address) == ("open", None, "Gizli Sokak 5")


def test_no_is_remembered_and_next_one_is_offered(match_env):
    ayse = match_env["login"]("ayse")
    need, first = match_env["need"], match_env["donation"]
    second = _donation(match_env)
    assert _suggested(ayse) == [(need, first)]
    assert _answer(ayse, need, first, False).status_code == 200
    assert _suggested(ayse) == [(need, second)]
    assert _get(Listing, first).status == "open"
    # Fikrini değiştiren kişi reddettiği bağışı ilanlardan yine isteyebilir
    claim = {"claimer_name": "A", "claimer_phone": "1", "claimer_address": "B"}
    assert ayse.post(f"/api/listings/{first}/match", json=claim).status_code == 200


def test_self_found_donation_also_pauses_the_need(match_env):
    ayse = match_env["login"]("ayse")
    claim = {"claimer_name": "A", "claimer_phone": "1", "claimer_address": "B"}
    assert ayse.post(f"/api/listings/{match_env['donation']}/match", json=claim).status_code == 200
    assert _get(Listing, match_env["need"]).fulfilled_by_id == match_env["donation"]
    _donation(match_env)
    assert _suggested(ayse) == []


def _wait(env, hours):  # noqa: F811
    """Bağışın son sorulma zamanını geriye alarak süre geçmiş gibi yapar."""
    row = _get(Listing, env["donation"])
    row.offered_at -= timedelta(hours=hours)
    db.session.commit()


def test_longest_waiting_person_is_asked_first(match_env):
    fatma_need, donation = _need(match_env, "fatma"), match_env["donation"]
    ayse, fatma = match_env["login"]("ayse"), match_env["login"]("fatma")
    # Fatma siteye önce girse de sıra Ayşe'de; Fatma arama yoluyla da öne geçemez
    assert _suggested(fatma) == []
    assert _answer(fatma, fatma_need, donation, True).status_code == 409
    claim = {"claimer_name": "A", "claimer_phone": "1", "claimer_address": "B"}
    assert fatma.post(f"/api/listings/{donation}/match", json=claim).status_code == 409
    held = {item["id"]: item["is_held"] for item in fatma.get("/api/listings").get_json()}
    assert held[donation] is True
    assert ayse.get("/api/listings/suggestions").get_json()[0]["held_until"]
    # Hayır deyince sıra beklemeden geçer
    assert _answer(ayse, match_env["need"], donation, False).status_code == 200
    assert _suggested(fatma) == [(fatma_need, donation)]
    assert _answer(fatma, fatma_need, donation, True).status_code == 200
    assert _get(Listing, donation).matched_donor_id == match_env["ids"]["fatma"]


def test_turn_passes_when_there_is_no_answer(match_env):
    fatma_need, donation = _need(match_env, "fatma"), match_env["donation"]
    ayse, fatma = match_env["login"]("ayse"), match_env["login"]("fatma")
    _suggested(ayse)
    _wait(match_env, 23)
    assert _suggested(fatma) == []
    _wait(match_env, 1)
    assert purge_expired_reports() is not None  # saatlik görev sırayı kendiliğinden ilerletir
    assert _suggested(fatma) == [(fatma_need, donation)]
    assert _suggested(ayse) == []
    # İkisi de cevap vermezse bağış herkese açılır ve soru ikisine de görünür
    _wait(match_env, 24)
    assert _suggested(ayse) == [(match_env["need"], donation)]
    assert _suggested(fatma) == [(fatma_need, donation)]


def test_donation_is_not_held_forever(match_env):
    match_env["app"].config["SUGGESTION_MAX_HOLDS"] = 1
    _need(match_env, "fatma")
    ayse, fatma = match_env["login"]("ayse"), match_env["login"]("fatma")
    _suggested(ayse)
    _wait(match_env, 24)
    claim = {"claimer_name": "A", "claimer_phone": "1", "claimer_address": "B"}
    assert fatma.post(f"/api/listings/{match_env['donation']}/match", json=claim).status_code == 200


def test_one_person_is_asked_about_one_donation_at_a_time(match_env):
    second, fatma_need = _donation(match_env), _need(match_env, "fatma")
    ayse, fatma = match_env["login"]("ayse"), match_env["login"]("fatma")
    assert _suggested(ayse) == [(match_env["need"], match_env["donation"])]
    assert _suggested(fatma) == [(fatma_need, second)]


def test_cancelled_donation_goes_to_the_next_person(match_env):
    fatma_need, donation = _need(match_env, "fatma"), match_env["donation"]
    ayse, fatma = match_env["login"]("ayse"), match_env["login"]("fatma")
    _suggested(ayse)
    _answer(ayse, match_env["need"], donation, True)
    assert ayse.post(f"/api/listings/{donation}/cancel", json={}).status_code == 200
    assert _suggested(ayse) == []
    assert _suggested(fatma) == [(fatma_need, donation)]


def test_hold_ends_when_the_asked_person_removes_the_need(match_env):
    fatma_need, donation = _need(match_env, "fatma"), match_env["donation"]
    ayse, fatma = match_env["login"]("ayse"), match_env["login"]("fatma")
    _suggested(ayse)
    ayse.delete(f"/api/listings/{match_env['need']}")
    assert _suggested(fatma) == [(fatma_need, donation)]


def test_answer_is_limited_to_the_owner_and_real_matches(match_env):
    need, donation = match_env["need"], match_env["donation"]
    assert _answer(match_env["app"].test_client(), need, donation, True).status_code == 401
    assert _answer(match_env["login"]("fatma"), need, donation, True).status_code == 404
    ayse = match_env["login"]("ayse")
    assert _answer(ayse, need, _donation(match_env, "Hasta yatağı"), True).status_code == 409
    for payload in ({}, {"donation_id": donation, "accept": "evet"}, {"donation_id": True, "accept": True}):
        assert ayse.post(f"/api/listings/{need}/suggestion", json=payload).status_code == 400
    _get(User, match_env["ids"]["ayse"]).is_verified = False
    db.session.commit()
    assert _suggested(ayse) == []
    assert _answer(ayse, need, donation, True).status_code == 403
    assert match_env["login"]("donor").get("/api/listings/suggestions").get_json() == []


def test_donor_learns_only_how_many_people_need_it(match_env):
    donor = match_env["login"]("donor")
    ad = {"title": "Tekerlekli sandalye", "description": "Temiz", "category": "Medikal", "max_weight_kg": "120"}
    body = donor.post("/api/listings", json=ad).get_json()
    assert body["matching_need_count"] == 1
    assert body["listing"]["max_weight_kg"] == 120
    for bad in ("0", "-5", "çok", "1000", "12.5"):
        assert donor.post("/api/listings", json={**ad, "max_weight_kg": bad}).status_code == 400


@pytest.mark.parametrize("text,folds", [
    ("Katlanır", True), ("Katlanıyor", True), ("Katlanabiliyor", True),
    ("Katlanmıyor", False), ("Katlanır değil", False),
])
def test_folding_answer_is_understood(text, folds):
    result = check_suitability(_ad("Katlanır tekerlekli sandalye"), _ad("Tekerlekli sandalye", text))
    assert ("Katlanabiliyor" in result.reasons) is folds
