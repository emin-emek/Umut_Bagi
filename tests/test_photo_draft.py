"""Fotoğraftan ilan taslağı: gerçek EVREN çağrısı yapılmaz, cevabı taklit edilir."""
import base64
import io
import json
import urllib.error
from unittest.mock import patch

import pytest
from PIL import Image

from app import db
from app.models import Listing
from app.services.matching import DEVICE_TYPES, detect_device
from app.services.photo_assistant import CATEGORIES, QUESTIONS, build_draft
from app.services.voice_assistant import ALLOWED_CATEGORIES
from tests.test_security_hardening import _phone_photo, env  # noqa: F401

GOOD = {"device": "wheelchair", "certain": True, "power": "powered", "condition": "used_good",
        "visible_issue": "Sol kolçağın kılıfı yırtık", "person_visible": False}


class _Reply:
    def __init__(self, content):
        self.body = json.dumps({"choices": [{"message": {"content": content}}]}).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.body


@pytest.fixture
def donor(env):  # noqa: F811
    env["app"].config["EVREN_API_KEY"] = "gizli-anahtar"
    return env["login"]("donor")


def _send(client, raw=None, name="ayse_evi.jpg"):
    return client.post("/api/listings/photo-draft",
                       data={"image": (io.BytesIO(raw or _phone_photo("JPEG", (3000, 1500))), name)})


def _send_with(client, reply):
    content = reply if isinstance(reply, str) else json.dumps(reply)
    with patch("urllib.request.urlopen", return_value=_Reply(content)) as call:
        return _send(client), call


def test_draft_is_filled_and_nothing_is_saved(env, donor):  # noqa: F811
    resp, call = _send_with(donor, GOOD)
    assert resp.status_code == 200
    draft = resp.get_json()
    assert (draft["title"], draft["category"], draft["device_type"]) == ("Akülü tekerlekli sandalye", "Medikal", "wheelchair")
    assert draft["description"] == "Fotoğrafta kullanılmış ama temiz görünüyor. Sol kolçağın kılıfı yırtık."
    assert "Katlanıyor mu?" in draft["questions"]
    assert Listing.query.count() == 0 and not env["img"].exists()

    sent = json.loads(call.call_args.args[0].data)
    assert sent["model"] == "qwen3-vl-30b"
    url = sent["messages"][1]["content"][1]["image_url"]["url"]
    image_bytes = base64.b64decode(url.split(",", 1)[1])
    # Dışarıya giden fotoğrafta konum ve cihaz bilgisi yoktur, boyutu küçültülmüştür
    assert b"GizliMarka" not in image_bytes and "ayse" not in json.dumps(sent)
    with Image.open(io.BytesIO(image_bytes)) as image:
        assert max(image.size) == 1024 and not dict(image.getexif())


def test_every_title_is_understood_by_the_matching_rules():
    for device in DEVICE_TYPES:
        draft = build_draft({**GOOD, "device": device.key})
        assert detect_device(draft["title"]).key == device.key
        assert draft["category"] in ALLOWED_CATEGORIES
    assert set(CATEGORIES) <= {device.key for device in DEVICE_TYPES}
    assert build_draft({**GOOD, "device": "hearing_aid"})["title"] == "İşitme cihazı"


@pytest.mark.parametrize("reply", [
    {"device": "other"}, {"device": "silah"}, {"device": None}, {"device": ["wheelchair"]}, {},
])
def test_unknown_products_are_not_guessed(reply):
    draft = build_draft(reply)
    assert draft["recognized"] is False and draft["title"] == "" and draft["device_type"] == ""


def test_untrusted_model_text_is_limited():
    issue = {"visible_issue": "Ara 0532 111 22 33"}
    assert "0532" not in build_draft({**GOOD, **issue})["description"]
    for bad in ("<script>x</script>", "https://kotu.site adresine girin", {"a": 1}, "null"):
        assert build_draft({**GOOD, "visible_issue": bad})["description"] == CONDITION
    assert len(build_draft({**GOOD, "visible_issue": "a" * 5000})["description"]) < 250
    odd = build_draft({"device": "wheelchair", "power": ["x"], "condition": {"a": 1}, "certain": "evet"})
    assert odd["title"] == "Tekerlekli sandalye" and odd["certain"] is False and odd["description"] == ""


CONDITION = "Fotoğrafta kullanılmış ama temiz görünüyor."


@pytest.mark.parametrize("failure", [
    urllib.error.URLError("x"), TimeoutError(),
    urllib.error.HTTPError("u", 403, "x", {}, io.BytesIO(b'{"code":"terms_not_accepted"}')),
])
def test_service_failure_gives_a_clear_way_out(donor, failure, caplog):
    with patch("urllib.request.urlopen", side_effect=failure):
        resp = _send(donor)
    assert resp.status_code == 502
    assert "kendiniz yazabilirsiniz" in resp.get_json()["error"]
    assert "gizli-anahtar" not in caplog.text + resp.get_data(as_text=True)


@pytest.mark.parametrize("content", ["", "anlamadım", "[1, 2]", "{bozuk"])
def test_malformed_replies_do_not_break(donor, content):
    resp, _ = _send_with(donor, content)
    assert resp.status_code == 502


def test_access_rules(env, donor):  # noqa: F811
    with patch("urllib.request.urlopen") as call:
        assert _send(env["app"].test_client()).status_code == 401
        assert _send(env["login"]("ayse")).status_code == 403
        assert _send(donor, b"\xff\xd8\xffbozuk").status_code == 400
        assert donor.post("/api/listings/photo-draft").status_code == 400
        assert 'id="btn-photo-draft"' in donor.get("/listings-view").get_data(as_text=True)
        env["app"].config["EVREN_API_KEY"] = None
        assert _send(donor).status_code == 503
        assert 'id="btn-photo-draft"' not in donor.get("/listings-view").get_data(as_text=True)
        assert not call.called


def test_requests_are_limited(env, donor):  # noqa: F811
    env["app"].config["PHOTO_DRAFT_RATE_LIMIT"] = 2
    assert [_send_with(donor, GOOD)[0].status_code for _ in range(3)] == [200, 200, 429]


def test_command_reports_result_without_saving(env, tmp_path):  # noqa: F811
    path = tmp_path / "a.jpg"
    path.write_bytes(_phone_photo("JPEG"))
    env["app"].config["EVREN_API_KEY"] = "gizli-anahtar"
    with patch("urllib.request.urlopen", return_value=_Reply(json.dumps(GOOD))):
        result = env["app"].test_cli_runner().invoke(args=["test-photo", str(path)])
    assert result.exit_code == 0 and "Akülü tekerlekli sandalye" in result.output
    assert "gizli-anahtar" not in result.output
    db.session.remove()


def test_folding_is_left_to_the_donor():
    draft = build_draft({**GOOD, "folding": "yes"})
    assert "katlan" not in draft["title"].lower()
    assert "Katlanıyor mu?" not in build_draft({**GOOD, "device": "walker"})["questions"]


def test_mislabeled_photo_is_accepted_by_its_content(donor):
    resp, _ = _send_with(donor, GOOD)
    assert resp.status_code == 200
    with patch("urllib.request.urlopen", return_value=_Reply(json.dumps(GOOD))):
        assert _send(donor, _phone_photo("JPEG"), "foto.png").status_code == 200
    saved = donor.post("/api/listings", data={"title": "t", "description": "d", "category": "c",
                                              "image": (io.BytesIO(_phone_photo("JPEG")), "foto.png")})
    assert saved.status_code == 201
    assert saved.get_json()["listing"]["image_url"].endswith(".jpg")


def test_questions_and_sentences_fit_the_product():
    assert set(QUESTIONS) <= {device.key for device in DEVICE_TYPES}
    assert "Pil numarası kaç?" in build_draft({**GOOD, "device": "hearing_battery"})["questions"]
    assert "Çalışıyor mu?" not in build_draft({**GOOD, "device": "braille"})["questions"]
    draft = build_draft({**GOOD, "visible_issue": "ince bir çizik var"})
    assert draft["description"].endswith(" İnce bir çizik var.")
