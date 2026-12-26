"""Klavye, ekran okuyucu ve telefon için ortak kurallar."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import pytest

from tests.test_shipping import env  # noqa: F401 (env bir pytest fikstürüdür)

APP = Path(__file__).parent.parent / "app"
needs_node = pytest.mark.skipif(shutil.which("node") is None, reason="Node.js kurulu değil")

# main.js tarayıcısız yüklenir; verilen ifadenin sonucu yazdırılır
RUNNER = """
const vm = require("vm"), fs = require("fs");
const box = { console, setInterval() {}, setTimeout() {}, localStorage: { getItem: () => null, setItem() {} },
    document: { addEventListener() {}, querySelector: () => null, getElementById: () => null } };
box.window = box; box.addEventListener = () => {}; box.location = { pathname: "/" };
vm.createContext(box);
vm.runInContext(fs.readFileSync(process.argv[1], "utf8"), box);
process.stdout.write(JSON.stringify(vm.runInContext(process.argv[2], box)));
"""


def _run_js(expression):
    result = subprocess.run(
        ["node", "-e", RUNNER, str(APP / "static/js/main.js"), expression],
        capture_output=True, text=True, encoding="utf-8", timeout=30,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


@pytest.mark.parametrize("path", ["/", "/listings-view", "/auth/view", "/aydinlatma", "/olmayan-sayfa"])
def test_keyboard_reaches_accessibility_menu_first_then_can_skip_the_menu(env, path):  # noqa: F811
    html = env["app"].test_client().get(path, headers={"Accept": "text/html"}).get_data(as_text=True)
    assert html.index('id="a11y-toggle"') < html.index('href="#main-content"') < html.index("<header")
    assert re.search(r'<main[^>]+id="main-content"[^>]+tabindex="-1"', html)


@needs_node
def test_listing_buttons_say_which_listing_and_escape_its_title():
    listing = {"id": 7, "title": 'Baston" onfocus="x()<b>', "listing_type": "need", "status": "open",
               "approval_status": "approved", "can_buy": True, "created_by": 1}
    markup = _run_js(f'(l => listingActionsMarkup(l, {{id: 2, role: "donor"}}) + complaintMarkup(l, {{id: 2, role: "donor"}}))'
                     f"({json.dumps(listing)})")
    title = "Baston&quot; onfocus=&quot;x()&lt;b&gt;"
    for label in ("Elimde var", "Üstlen", "Şikâyet et"):
        assert f'aria-label="{label}: {title}"' in markup
    assert 'onfocus="' not in markup and "<b>" not in markup


def test_every_admin_row_button_names_its_record():
    text = (APP / "templates/admin.html").read_text(encoding="utf-8")
    script = text[text.index("<script>"):]
    buttons = re.findall(r'<(?:button|a)\b[^`]*?class="btn btn--sm[^`]*', script)
    assert len(buttons) >= 12
    for button in buttons:
        assert re.search(r'aria-label="[^"]*: [^"]*\$\{(?:esc|Number)\(', button), button[:120]


def test_wide_admin_tables_can_be_scrolled_with_the_keyboard(env):  # noqa: F811
    html = env["c"]["admin"].get("/admin").get_data(as_text=True)
    wraps = re.findall(r'<div class="table-wrap"[^>]*>', html)
    assert len(wraps) == 6
    assert all('tabindex="0"' in wrap and re.search(r'aria-label="[^"]+ tablosu"', wrap) for wrap in wraps)


def test_phone_menu_ends_above_the_accessibility_bar():
    """Yan çevrilmiş küçük telefonda "Çıkış yap" şeridin arkasında kalıyordu."""
    css = (APP / "static/css/style.css").read_text(encoding="utf-8")
    menu = re.search(r"\.nav-links \{ position: absolute;[^}]*\}", css).group()
    assert re.search(r"max-height: calc\(100dvh - [^;]*var\(--a11y-bar, 0px\)\)", menu) and "overflow-y: auto" in menu
