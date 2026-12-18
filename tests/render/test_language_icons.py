import base64
import xml.etree.ElementTree as ElementTree
from pathlib import Path

from devpulse.render.html import LANGUAGE_ICONS, language_icon_uri, render_html
from tests.db.events import make_event

ICON_DIR = Path(__file__).parents[2] / "src" / "devpulse" / "render" / "assets" / "icons"


def test_every_icon_file_is_a_plain_svg_without_scripts() -> None:
    for name in set(LANGUAGE_ICONS.values()):
        data = (ICON_DIR / name).read_bytes()
        assert ElementTree.fromstring(data).tag == "{http://www.w3.org/2000/svg}svg"
        assert b"<script" not in data.lower()


def test_a_csharp_card_shows_the_logo_in_the_language_chip() -> None:
    html = render_html(make_event(language="csharp"))
    encoded = base64.b64encode((ICON_DIR / "csharp.svg").read_bytes()).decode("ascii")
    assert 'class="chip language has-icon"' in html
    assert f'<img class="icon" src="data:image/svg+xml;base64,{encoded}"' in html


def test_python3_uses_the_python_logo() -> None:
    assert language_icon_uri("python3") == language_icon_uri("python")
    assert language_icon_uri("python") is not None


def test_a_language_without_a_logo_keeps_the_plain_chip() -> None:
    html = render_html(make_event(language="ruby"))
    assert language_icon_uri("ruby") is None
    assert 'class="chip language"' in html
    assert 'class="icon"' not in html
