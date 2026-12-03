from pathlib import Path

import pytest
from fontTools.ttLib import TTFont

from devpulse.render.layout import CHAR_WIDTH_EM

FONT_DIR = Path(__file__).parents[2] / "src" / "devpulse" / "render" / "assets" / "fonts"


@pytest.mark.parametrize("file_name", ["FiraCode-Regular.woff2", "FiraCode-Bold.woff2"])
def test_the_layout_uses_the_real_advance_width_of_the_bundled_font(file_name: str) -> None:
    font = TTFont(FONT_DIR / file_name)
    units = float(font["head"].unitsPerEm)
    advances = {float(font["hmtx"][glyph][0]) for glyph in ("A", "i", "W", "space")}
    assert len(advances) == 1
    assert advances.pop() / units == pytest.approx(CHAR_WIDTH_EM, abs=1e-4)
