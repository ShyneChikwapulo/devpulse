import os
import re
from collections.abc import Callable
from pathlib import Path

import pytest

from devpulse.core.code import normalise_code
from devpulse.core.events import SolutionEvent
from devpulse.render.canvas import HEIGHT_PX, SCALE, WIDTH_PX
from devpulse.render.html import render_cards, render_html
from devpulse.render.layout import CodeDoesNotFit
from devpulse.render.png import get_rasterizer, png_size
from tests.render.test_html import rendered_lines

MakeEvent = Callable[..., SolutionEvent]
ReadSolution = Callable[[str], str]
LONG_SOLUTION = "0002-add-two-numbers"


def font_size(card: str) -> str:
    match = re.search(r"\.code \{\s*font-size: ([\d.]+)px", card)
    assert match is not None
    return match.group(1)


def test_a_short_solution_is_one_card_without_a_page_chip(make_event: MakeEvent) -> None:
    cards = render_cards(make_event())
    assert len(cards) == 1
    assert 'class="chip page"' not in cards[0]


def test_a_long_real_solution_is_split_into_exact_pages(
    make_event: MakeEvent, read_solution: ReadSolution
) -> None:
    raw = read_solution(LONG_SOLUTION)
    cards = render_cards(make_event(code=raw))
    assert len(cards) == 2
    shown = [line for card in cards for line in rendered_lines(card)]
    assert shown == normalise_code(raw).split("\n")
    assert 'class="chip page">1/2</span>' in cards[0]
    assert 'class="chip page">2/2</span>' in cards[1]


def test_every_page_of_a_solution_uses_the_same_font_size(
    make_event: MakeEvent, read_solution: ReadSolution
) -> None:
    cards = render_cards(make_event(code=read_solution(LONG_SOLUTION)))
    assert len({font_size(card) for card in cards}) == 1


def test_the_single_card_function_refuses_a_solution_that_needs_several(
    make_event: MakeEvent, read_solution: ReadSolution
) -> None:
    with pytest.raises(CodeDoesNotFit, match="2 cards"):
        render_html(make_event(code=read_solution(LONG_SOLUTION)))


@pytest.mark.render
def test_every_page_of_a_long_solution_renders(
    make_event: MakeEvent, read_solution: ReadSolution, tmp_path: Path
) -> None:
    rasterizer = get_rasterizer(os.environ.get("DEVPULSE_RASTERIZER", "playwright"))
    for number, html in enumerate(render_cards(make_event(code=read_solution(LONG_SOLUTION)))):
        destination = tmp_path / f"{number}.png"
        rasterizer.rasterize(html, destination)
        assert png_size(destination) == (WIDTH_PX * SCALE, HEIGHT_PX * SCALE)
