import math
from collections.abc import Callable

from devpulse.core.events import SolutionEvent
from devpulse.render.canvas import HEIGHT_PX, WIDTH_PX
from devpulse.render.html import TITLE_LINE_WIDTH_PX, render_html, title_font_px
from devpulse.render.layout import CHAR_WIDTH_EM
from tests.render.test_html import rendered_lines

MakeEvent = Callable[..., SolutionEvent]


def test_longer_titles_never_get_a_larger_font() -> None:
    sizes = [title_font_px("x" * length) for length in range(1, 100)]
    assert sizes == sorted(sizes, reverse=True)


def test_titles_up_to_80_characters_need_at_most_two_lines_by_character_count() -> None:
    for length in range(1, 81):
        size = title_font_px("x" * length)
        per_line = int(TITLE_LINE_WIDTH_PX // (CHAR_WIDTH_EM * size))
        assert math.ceil(length / per_line) <= 2, length


def test_the_card_uses_the_portrait_canvas(make_event: MakeEvent) -> None:
    html = render_html(make_event())
    assert f"width: {WIDTH_PX}px" in html
    assert f"height: {HEIGHT_PX}px" in html


def test_both_font_weights_are_embedded(make_event: MakeEvent) -> None:
    html = render_html(make_event())
    assert html.count("data:font/woff2;base64,") == 2
    assert "font-weight: 700" in html


def test_the_layout_check_is_part_of_the_card(make_event: MakeEvent) -> None:
    html = render_html(make_event())
    assert "data-layout" in html
    assert 'data-layout="ok"' not in html


def test_a_divide_assign_is_kept_but_drawn_without_a_ligature(make_event: MakeEvent) -> None:
    code = "int x = 9;\nx /= 10;"
    html = render_html(make_event(code=code))
    assert rendered_lines(html) == code.split("\n")
    assert 'nolig">/=</span>' in html


def test_titles_up_to_30_characters_fit_on_one_line() -> None:
    for length in range(1, 31):
        size = title_font_px("x" * length)
        per_line = int(TITLE_LINE_WIDTH_PX // (CHAR_WIDTH_EM * size))
        assert length <= per_line, length


def test_the_layout_check_covers_the_character(make_event: MakeEvent) -> None:
    html = render_html(make_event())
    assert "querySelector('.character')" in html
