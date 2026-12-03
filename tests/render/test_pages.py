import math

import pytest

from devpulse.render.layout import (
    CHAR_WIDTH_EM,
    CODE_HEIGHT_PX,
    CODE_WIDTH_PX,
    MIN_FONT_PX,
    CodeDoesNotFit,
)
from devpulse.render.pages import plan_pages, split_pages


def numbered(count: int) -> list[str]:
    return [f"    line {index}" for index in range(count)]


@pytest.mark.parametrize(("total", "count"), [(5, 2), (17, 2), (37, 2), (60, 3), (100, 4), (23, 3)])
def test_pages_hold_every_line_once_and_in_order(total: int, count: int) -> None:
    lines = numbered(total)
    capacity = math.ceil(total / count) + 2
    pages = split_pages(lines, count, capacity)
    assert len(pages) == count
    assert [line for page in pages for line in page] == lines
    assert all(0 < len(page) <= capacity for page in pages)


def test_one_page_keeps_all_lines() -> None:
    lines = numbered(5)
    assert split_pages(lines, 1, 5) == (tuple(lines),)


def test_a_blank_line_is_the_preferred_place_to_split() -> None:
    lines = numbered(20)
    lines[9] = ""
    pages = split_pages(lines, 2, 14)
    assert pages[0][-1] == ""


def test_a_shallow_indent_is_preferred_when_there_is_no_blank_line() -> None:
    lines = ["        deep"] * 20
    lines[10] = "    shallow"
    pages = split_pages(lines, 2, 14)
    assert pages[1][0] == "    shallow"


def test_an_impossible_split_is_rejected() -> None:
    with pytest.raises(ValueError, match="fit"):
        split_pages(numbered(10), 2, 4)


def test_short_code_is_one_page_at_a_comfortable_size() -> None:
    plan = plan_pages(["public class A {", "}"])
    assert len(plan.pages) == 1
    assert plan.layout.font_px >= 20


def test_a_tall_solution_is_split_into_pages_of_one_font_size() -> None:
    lines = [f"    value_{index} = {index};" for index in range(60)]
    plan = plan_pages(lines)
    assert len(plan.pages) > 1
    assert [line for page in plan.pages for line in page] == lines
    tallest = max(len(page) for page in plan.pages)
    assert plan.layout.rows == tallest
    assert plan.layout.font_px >= 20
    assert tallest * plan.layout.line_height_px <= CODE_HEIGHT_PX


def test_a_solution_as_wide_as_a_real_one_fits_in_two_pages() -> None:
    plan = plan_pages(["x" * 80] * 37)
    assert len(plan.pages) == 2
    assert plan.layout.font_px == 16.0


@pytest.mark.parametrize(("rows", "columns"), [(40, 60), (37, 80), (100, 30), (25, 70)])
def test_every_page_stays_inside_the_code_area(rows: int, columns: int) -> None:
    lines = ["x" * columns] * rows
    plan = plan_pages(lines)
    layout = plan.layout
    assert [line for page in plan.pages for line in page] == lines
    assert layout.font_px >= MIN_FONT_PX
    assert layout.font_px * CHAR_WIDTH_EM * columns <= CODE_WIDTH_PX
    assert max(len(page) for page in plan.pages) * layout.line_height_px <= CODE_HEIGHT_PX


def test_lines_too_wide_for_a_readable_font_are_rejected() -> None:
    with pytest.raises(CodeDoesNotFit, match="columns"):
        plan_pages(["x" * 200])


def test_more_than_the_allowed_pages_is_rejected() -> None:
    with pytest.raises(CodeDoesNotFit, match="cards"):
        plan_pages(["x = 1"] * 400)


def test_nothing_to_lay_out_is_an_error() -> None:
    with pytest.raises(ValueError, match="no code"):
        plan_pages([""])
