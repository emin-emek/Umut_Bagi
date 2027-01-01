"""Sesle ilan: tek sorunun cevabı, eşyanın tanınması, seçim kutusunda elle yazılan eşya ve ilan metni denetimi."""
import json

import pytest

from app.models import Listing
from app.services import voice_listing
from tests.test_shipping import ADDRESS, PHONE, env  # noqa: F401 (env bir pytest fikstürüdür)


def _answer(env, who, field, text):  # noqa: F811
    return env["c"][who].post("/api/voice/listing-answer", json={"field": field, "transcript": text})


def _value(env, who, field, text):  # noqa: F811
    return _answer(env, who, field, text).get_json()["value"]


def _create(env, who, **changes):  # noqa: F811
    data = {
        "title": "Baston", "description": "Az kullanıldı.", "category": "Medikal",
        "listing_type": "need" if who == "disabled" else "donation",
        "contact_phone": PHONE, "contact_address": ADDRESS, **changes,
    }
    return env["c"][who].post("/api/listings", data=data)


def test_item_answer_finds_the_device_and_what_was_already_said(env):  # noqa: F811
    item = _value(env, "donor", "item", "Elimde akülü katlanır bir tekerlekli sandalye var, bağışlamak istiyorum")
    assert item["device"] == "wheelchair" and item["title"] == "Tekerlekli sandalye"
    assert item["specs"] == {"power": "akulu", "folding": "evet"}  # Söylenen özellik yeniden sorulmaz
    assert _value(env, "donor", "item", "312 numara işitme cihazı pili")["specs"] == {"battery": "312"}
    assert _value(env, "disabled", "item", "Antalya Muratpaşa'da yürüteç arıyorum")["place"] == "Muratpaşa/Antalya"


def test_unknown_item_keeps_its_own_name(env):  # noqa: F811
    item = _value(env, "donor", "item", "Elimde bir satranç takımı var")
    assert item["device"] == "other" and item["title"] == "Satranç takımı" and item["category"] == "Diğer"
    assert _answer(env, "donor", "item", "ıı").get_json()["message"]


def test_ai_is_asked_only_when_local_rules_do_not_know(monkeypatch):
    asked = []

    def fake(transcript, listing_type, **settings):
        asked.append(transcript)
        return {"engine": "evren", "draft": {"device_name": "tekerlekli sandalye", "category": "Medikal"}}

    monkeypatch.setattr(voice_listing, "analyze_voice_transcript", fake)
    assert voice_listing.parse_item("beyaz baston", "need", api_key="x")[0]["device"] == "white_cane" and not asked
    assert voice_listing.parse_item("motorlu koltuk", "need", api_key="x")[0]["device"] == "wheelchair"
    assert asked == ["motorlu koltuk"]
    voice_listing.parse_item("0532 123 45 67 koltuk", "need", api_key="x")
    assert len(asked) == 1  # Kişisel bilgi içeren cümle hiç gönderilmez


@pytest.mark.parametrize("field,text", [
    ("item", "tekerlekli sandalye numaram 0532 123 45 67"), ("note", "beni 0532 123 45 67 numaradan arayın"),
    ("note", "Lale Mah. 5. Sok. No: 3"),
])
def test_private_details_are_not_taken_into_the_listing(env, field, text):  # noqa: F811
    body = _answer(env, "disabled", field, text).get_json()
    assert body["value"] is None and "Güvenliğiniz için" in body["message"]


def test_other_answers(env):  # noqa: F811
    assert _value(env, "disabled", "phone", "sıfır beş yüz otuz iki yüz yirmi üç kırk beş altmış yedi") == "0532 123 45 67"
    assert _value(env, "donor", "place", "İzmir Konak") == "Konak/İzmir"
    assert _value(env, "donor", "note", "bir yıl kullanıldı") == "Bir yıl kullanıldı"


def test_typed_item_is_matched_without_ai(env, monkeypatch):  # noqa: F811
    env["app"].config["EVREN_API_KEY"] = "x"
    monkeypatch.setattr(voice_listing, "analyze_voice_transcript", lambda **_: pytest.fail("EVREN çağrıldı"))
    assert _value(env, "donor", "typed_item", "akülü sandalye") == "wheelchair"
    assert _value(env, "donor", "typed_item", "tekerlekli sandalye minderi") is None


def test_only_members_can_use_it(env):  # noqa: F811
    assert _answer(env, "admin", "item", "baston").status_code == 403
    assert _answer(env, "donor", "yok", "baston").status_code == 400
    assert _answer(env, "donor", "item", " ").status_code == 400
    anonymous = env["app"].test_client()
    assert anonymous.post("/api/voice/listing-answer", json={"field": "item", "transcript": "x"}).status_code == 401


def test_page_offers_typing_first_and_asks_questions_in_order(env):  # noqa: F811
    page = env["c"]["donor"].get("/listings-view").get_data(as_text=True)
    select = page[page.index('id="listing-device"'):]
    assert select.index('value="other"') < select.index('value="wheelchair"')
    assert 'id="listing-item-name"' in page and 'id="vlist-question"' in page
    schema = json.loads(page.split('id="device-schema">')[1].split("</script>")[0])
    assert schema["computer"]["category"] == "Teknoloji" and schema["wheelchair"]["category"] == "Medikal"


# --- İlan metni ve teslimat bilgisi ---


@pytest.mark.parametrize("changes", [
    {"title": "Baston 0532 123 45 67"}, {"description": "Lale Mah. 5. Sok. No: 3"}, {"description": "yaz: a@ornek.com"},
    {"description": "Önce para gönderin"}, {"description": "siktir git"},
])
def test_listing_text_follows_the_message_rules(env, changes):  # noqa: F811
    before = Listing.query.count()
    for who in ("donor", "disabled"):
        assert _create(env, who, **changes).status_code == 400
    assert Listing.query.count() == before


def test_need_requires_a_phone_and_an_address(env):  # noqa: F811
    assert "telefon" in _create(env, "disabled", contact_phone="abc").get_json()["error"]
    assert "adres" in _create(env, "disabled", contact_address="").get_json()["error"]
    assert _create(env, "disabled").status_code == 201
    assert _create(env, "donor", contact_phone="", contact_address="").status_code == 201
