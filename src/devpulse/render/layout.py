import math
from collections.abc import Sequence
from dataclasses import dataclass

CHAR_WIDTH_EM = 1200 / 1950
LINE_HEIGHT_EM = 1.5
TAB_SIZE = 4
CODE_WIDTH_PX = 800
CODE_HEIGHT_PX = 800
MAX_FONT_PX = 30.0
MIN_FONT_PX = 16.0


class CodeDoesNotFit(ValueError):
    """Raised when code would need a font smaller than the readable minimum."""


@dataclass(frozen=True)
class CodeLayout:
    font_px: float
    line_height_px: float
    columns: int
    rows: int


def compute_layout(lines: Sequence[str]) -> CodeLayout:
    """Pick the largest font at which all lines fit the code area.

    Fira Code is monospaced, so width is columns times a fixed advance. Tabs count as
    TAB_SIZE columns. The font is rounded down to half pixels so the code never overflows.
    """
    rows = len(lines)
    columns = max((len(line.expandtabs(TAB_SIZE)) for line in lines), default=0)
    if rows == 0 or columns == 0:
        raise ValueError("there is no code to lay out")
    by_width = CODE_WIDTH_PX / (CHAR_WIDTH_EM * columns)
    by_height = CODE_HEIGHT_PX / (LINE_HEIGHT_EM * rows)
    font = math.floor(min(MAX_FONT_PX, by_width, by_height) * 2) / 2
    if font < MIN_FONT_PX:
        raise CodeDoesNotFit(
            f"{rows} lines of up to {columns} columns need a {font:.1f}px font, "
            f"below the {MIN_FONT_PX:.0f}px minimum"
        )
    return CodeLayout(
        font_px=font, line_height_px=font * LINE_HEIGHT_EM, columns=columns, rows=rows
    )
