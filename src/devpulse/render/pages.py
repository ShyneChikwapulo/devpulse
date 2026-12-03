import math
from collections.abc import Sequence
from dataclasses import dataclass

from devpulse.render.layout import (
    CHAR_WIDTH_EM,
    CODE_HEIGHT_PX,
    CODE_WIDTH_PX,
    LINE_HEIGHT_EM,
    MAX_FONT_PX,
    MIN_FONT_PX,
    TAB_SIZE,
    CodeDoesNotFit,
    CodeLayout,
    compute_layout,
)

COMFORT_FONT_PX = 20.0
MAX_PAGES = 8
_BLANK_START_COST = 20


@dataclass(frozen=True)
class CodePages:
    layout: CodeLayout
    pages: tuple[tuple[str, ...], ...]


def _half_down(value: float) -> float:
    return math.floor(value * 2) / 2


def _indent_level(line: str) -> int:
    expanded = line.expandtabs(TAB_SIZE)
    return min((len(expanded) - len(expanded.lstrip(" "))) // TAB_SIZE, 8)


def _break_cost(lines: Sequence[str], index: int) -> int:
    """Rate starting a new page at lines[index]. Lower is better."""
    before, after = lines[index - 1], lines[index]
    if not after.strip():
        return _BLANK_START_COST
    if not before.strip():
        return 0
    return 1 + _indent_level(after)


def _best_break(lines: Sequence[str], candidates: range, ideal: int) -> int:
    return min(candidates, key=lambda index: (_break_cost(lines, index), abs(index - ideal)))


def split_pages(lines: Sequence[str], count: int, capacity: int) -> tuple[tuple[str, ...], ...]:
    """Split lines into count pages of at most capacity lines, without changing any line.

    Page boundaries stay close to an even split but prefer a blank line, then a shallow
    indent, so pages end at natural places. The lines of all pages joined equal the input.
    """
    total = len(lines)
    if count < 1 or count * capacity < total or total < count:
        raise ValueError("the lines do not fit that many pages")
    boundaries = [0]
    for page in range(1, count):
        start = boundaries[-1]
        remaining_pages = count - page
        low = max(start + 1, total - remaining_pages * capacity)
        high = min(start + capacity, total - remaining_pages)
        ideal = round(page * total / count)
        radius = max(2, math.ceil(total / count / 4))
        window = range(max(low, ideal - radius), min(high, ideal + radius) + 1)
        boundaries.append(_best_break(lines, window or range(low, high + 1), ideal))
    boundaries.append(total)
    return tuple(
        tuple(lines[first:last]) for first, last in zip(boundaries, boundaries[1:], strict=False)
    )


def plan_pages(lines: Sequence[str]) -> CodePages:
    """Choose a font size and the pages needed to show all the code at that size.

    Raises CodeDoesNotFit when the widest line would need a font below the readable minimum or
    when more than MAX_PAGES cards would be needed.
    """
    rows = len(lines)
    columns = max((len(line.expandtabs(TAB_SIZE)) for line in lines), default=0)
    if rows == 0 or columns == 0:
        raise ValueError("there is no code to lay out")
    width_font = min(MAX_FONT_PX, CODE_WIDTH_PX / (CHAR_WIDTH_EM * columns))
    target = _half_down(min(width_font, COMFORT_FONT_PX))
    if target < MIN_FONT_PX:
        raise CodeDoesNotFit(
            f"lines of up to {columns} columns need a {_half_down(width_font):.1f}px font, "
            f"below the {MIN_FONT_PX:.0f}px minimum"
        )
    try:
        single: CodeLayout | None = compute_layout(lines)
    except CodeDoesNotFit:
        single = None
    if single is not None and single.font_px >= target:
        return CodePages(single, (tuple(lines),))
    capacity = math.floor(CODE_HEIGHT_PX / (LINE_HEIGHT_EM * target))
    count = math.ceil(rows / capacity)
    if count > MAX_PAGES:
        raise CodeDoesNotFit(
            f"{rows} lines need {count} cards at {target:.1f}px, more than the {MAX_PAGES} allowed"
        )
    pages = split_pages(lines, count, capacity)
    tallest = max(len(page) for page in pages)
    font = _half_down(min(width_font, CODE_HEIGHT_PX / (LINE_HEIGHT_EM * tallest)))
    layout = CodeLayout(
        font_px=font, line_height_px=font * LINE_HEIGHT_EM, columns=columns, rows=tallest
    )
    return CodePages(layout, pages)
