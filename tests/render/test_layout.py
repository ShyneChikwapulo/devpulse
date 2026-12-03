import pytest

from devpulse.render.layout import (
    CHAR_WIDTH_EM,
    CODE_HEIGHT_PX,
    CODE_WIDTH_PX,
    LINE_HEIGHT_EM,
    MAX_FONT_PX,
    CodeDoesNotFit,
    compute_layout,
)


def test_short_code_gets_the_largest_font() -> None:
    assert compute_layout(["a", "b"]).font_px == MAX_FONT_PX


def test_wide_lines_shrink_the_font() -> None:
    wide = compute_layout(["x" * 60])
    narrow = compute_layout(["x" * 30])
    assert wide.font_px < narrow.font_px
    assert wide.columns == 60


def test_many_lines_shrink_the_font() -> None:
    assert compute_layout(["x"] * 20).font_px < compute_layout(["x"] * 5).font_px


def test_tabs_count_as_four_columns() -> None:
    assert compute_layout(["\tx"]).columns == 5


@pytest.mark.parametrize(
    "lines",
    [["x" * 60], ["x"] * 20, ["x" * 33] * 11, ["short", "x" * 47, "end"]],
)
def test_the_code_never_overflows_the_panel(lines: list[str]) -> None:
    layout = compute_layout(lines)
    assert layout.font_px * CHAR_WIDTH_EM * layout.columns <= CODE_WIDTH_PX
    assert layout.rows * layout.font_px * LINE_HEIGHT_EM <= CODE_HEIGHT_PX


def test_code_that_cannot_fit_is_rejected() -> None:
    with pytest.raises(CodeDoesNotFit):
        compute_layout(["x" * 200])


@pytest.mark.parametrize("lines", [[], [""], ["", ""]])
def test_nothing_to_lay_out_is_an_error(lines: list[str]) -> None:
    with pytest.raises(ValueError, match="no code"):
        compute_layout(lines)
