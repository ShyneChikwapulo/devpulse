from collections.abc import Callable
from html.parser import HTMLParser

import pytest

from devpulse.core.code import normalise_code
from devpulse.core.events import Difficulty, SolutionEvent
from devpulse.render.html import render_html
from devpulse.render.layout import CodeDoesNotFit
from devpulse.render.theme import REFERENCE

MakeEvent = Callable[..., SolutionEvent]


class LineCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.lines: list[str] = []
        self._buffer: list[str] = []
        self._depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if self._depth:
            self._depth += 1
        elif tag == "div" and ("class", "line") in attrs:
            self._depth = 1
            self._buffer = []

    def handle_endtag(self, tag: str) -> None:
        if self._depth:
            self._depth -= 1
            if self._depth == 0:
                self.lines.append("".join(self._buffer))

    def handle_data(self, data: str) -> None:
        if self._depth:
            self._buffer.append(data)


def rendered_lines(html: str) -> list[str]:
    collector = LineCollector()
    collector.feed(html)
    return collector.lines


@pytest.mark.parametrize("folder", ["0001-two-sum", "0009-palindrome-number"])
def test_the_card_shows_the_exact_code_of_real_solutions(
    make_event: MakeEvent, read_solution: Callable[[str], str], folder: str
) -> None:
    raw = read_solution(folder)
    html = render_html(make_event(code=raw))
    assert rendered_lines(html) == normalise_code(raw).split("\n")


def test_special_characters_are_shown_literally(make_event: MakeEvent) -> None:
    code = 'if (a <= b && c != d) { x = "<b>&amp;"; }\n{{ 7 * 7 }}\n\ttabbed {% raw %}'
    html = render_html(make_event(code=code, language="csharp"))
    assert rendered_lines(html) == code.split("\n")
    assert "<b>&amp;" not in html


def test_text_from_the_event_is_escaped(make_event: MakeEvent) -> None:
    html = render_html(make_event(title="A < B & C"))
    assert "A &lt; B &amp; C" in html
    assert "A < B & C" not in html


def test_the_card_carries_the_metadata(make_event: MakeEvent) -> None:
    html = render_html(make_event())
    assert "Two Sum" in html
    assert "LeetCode #1" in html
    assert "Easy" in html
    assert "C#" in html
    assert "Shine Chikwapulo" in html
    assert "data:font/woff2;base64," in html


def test_difficulty_sets_the_chip_colour(make_event: MakeEvent) -> None:
    html = render_html(make_event(difficulty=Difficulty.MEDIUM))
    assert REFERENCE.difficulty_colors["Medium"] in html


def test_a_missing_difficulty_leaves_out_the_chip(make_event: MakeEvent) -> None:
    html = render_html(make_event(difficulty=None))
    assert 'class="chip difficulty"' not in html


def test_code_that_is_too_large_is_rejected(make_event: MakeEvent) -> None:
    with pytest.raises(CodeDoesNotFit):
        render_html(make_event(code="\n".join(["x = 1"] * 60), language="python"))


def test_the_card_reports_when_its_font_has_loaded(make_event: MakeEvent) -> None:
    html = render_html(make_event())
    assert "document.fonts.load" in html
    assert 'data-fonts="loaded"' not in html


def test_the_footer_shows_the_name_and_not_the_github_address(make_event: MakeEvent) -> None:
    html = render_html(make_event())
    assert "Shine Chikwapulo" in html
    assert "github.com/" not in html


def test_the_character_and_the_photo_are_embedded(make_event: MakeEvent) -> None:
    html = render_html(make_event())
    assert html.count("data:image/png;base64,") == 2
