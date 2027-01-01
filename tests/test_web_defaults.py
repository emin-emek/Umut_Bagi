"""Hata sayfaları, güvenlik başlıkları ve sayfalarda görünen Türkçe harfler."""
import re
from pathlib import Path

import pytest

from app.services import fast_login
from tests.test_shipping import _config, env  # noqa: F401 (env bir pytest fikstürüdür)
from app import create_app

HTML = {"Accept": "text/html,application/xhtml+xml"}


def test_missing_page_is_turkish_and_keeps_the_menu(env):  # noqa: F811
    response = env["app"].test_client().get("/olmayan-sayfa", headers=HTML)
    html = response.get_data(as_text=True)
    assert response.status_code == 404
    assert "Sayfa bulunamadı" in html and "Ana sayfaya dön" in html and 'lang="tr"' in html
    assert "Not Found" not in html and "olmayan-sayfa" not in html


def test_missing_api_address_is_json(env):  # noqa: F811
    response = env["app"].test_client().get("/api/olmayan", headers=HTML)
    assert response.status_code == 404 and "Sayfa bulunamadı" in response.get_json()["error"]


def test_method_error_keeps_its_header(env):  # noqa: F811
    response = env["app"].test_client().delete("/aydinlatma", headers=HTML)
    assert response.status_code == 405 and "GET" in response.headers["Allow"]
    assert "Method Not Allowed" not in response.get_data(as_text=True)


def test_unexpected_error_does_not_leak_details(env, monkeypatch):  # noqa: F811
    app = env["app"]
    app.config.update(PROPAGATE_EXCEPTIONS=False)
    monkeypatch.setattr("app.routes.pages.notice_sections", lambda: 1 / 0)
    response = app.test_client().get("/aydinlatma", headers=HTML)
    html = response.get_data(as_text=True)
    assert response.status_code == 500 and "Bir sorun oluştu" in html
    assert "ZeroDivision" not in html and "Traceback" not in html


def test_broken_error_page_still_says_something(env, monkeypatch):  # noqa: F811
    def broken(*args, **kwargs):
        raise RuntimeError("şablon bozuk")

    monkeypatch.setattr("app.errors.render_template", broken)
    response = env["app"].test_client().get("/olmayan-sayfa", headers=HTML)
    assert response.status_code == 404 and "Sayfa bulunamadı" in response.get_data(as_text=True)


def test_page_forms_and_limits_answer_with_a_page(env):  # noqa: F811
    env["app"].config["CSRF_ENABLED"] = True
    client = env["c"]["donor"]
    expired = client.post("/bildirimler/tercih", data={"sms": "off"}, headers=HTML)
    assert expired.status_code == 403 and "Sayfanın süresi dolmuş" in expired.get_data(as_text=True)
    api = client.post("/api/auth/logout", headers=HTML)
    assert api.status_code == 403 and "CSRF" in api.get_json()["error"]
    member = client.get("/admin", headers=HTML)
    assert member.status_code == 403 and "yalnızca yöneticilere" in member.get_data(as_text=True)


@pytest.mark.parametrize("path", ["/", "/olmayan-sayfa", "/api/health", "/static/js/main.js"])
def test_every_response_has_the_security_headers(env, path):  # noqa: F811
    headers = env["app"].test_client().get(path).headers
    assert headers["X-Content-Type-Options"] == "nosniff" and headers["X-Frame-Options"] == "DENY"
    assert headers["Referrer-Policy"] == "same-origin" and "microphone=(self)" in headers["Permissions-Policy"]
    assert "Strict-Transport-Security" not in headers
    policy = headers.get("Content-Security-Policy", "")
    is_page = path in ("/", "/olmayan-sayfa")
    assert ("frame-ancestors 'none'" in policy and "form-action 'self';" in policy) is is_page


def test_https_is_remembered_only_over_https(env):  # noqa: F811
    response = env["app"].test_client().get("/", base_url="https://localhost")
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000"


def test_fast_login_form_may_go_to_turkcell(tmp_path):
    settings = dict.fromkeys(fast_login.REAL_SETTINGS, "https://ornek.example/x")
    app = create_app(_config(tmp_path / "h.db", **settings, HIZLI_GIRIS_AUTHORIZE_URL="https://giris.example/oauth/authorize"))
    policy = app.test_client().get("/api/health").headers.get("Content-Security-Policy")
    assert policy is None
    policy = app.test_client().get("/olmayan-sayfa").headers["Content-Security-Policy"]
    assert "form-action 'self' https://giris.example;" in policy


def test_device_names_start_with_the_turkish_capital(env):  # noqa: F811
    html = env["c"]["disabled"].get("/listings-view").get_data(as_text=True)
    assert "İşitme cihazı pili</option>" in html and "Işitme" not in html


def test_pages_load_nothing_from_other_sites():
    root = Path(__file__).parent.parent / "app"
    for file in [*root.glob("templates/*.html"), root / "static/css/style.css"]:
        text = file.read_text(encoding="utf-8")
        assert not re.search(r"""(?:\ssrc=|<link[^>]+href=|url\()["']?https?://""", text), file.name


def test_listing_image_input_allows_gallery_selection(env):  # noqa: F811
    html = env["c"]["donor"].get("/listings-view").get_data(as_text=True)
    match = re.search(r'<input[^>]*id="listing-image"[^>]*>', html)
    assert match is not None
    assert "capture=" not in match.group(0)
