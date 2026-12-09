from io import BytesIO
from pathlib import Path

import pytest
from PIL import Image

from devpulse.publish.images import TARGET_WIDTH, ImageError, png_to_webp

BACKGROUND = (250, 230, 120)
INK = (20, 20, 80)


def make_png(path: Path, size: tuple[int, int] = (2160, 2700)) -> Path:
    image = Image.new("RGB", size, BACKGROUND)
    image.putpixel((10, 10), INK)
    image.save(path, "PNG")
    return path


def test_a_card_is_scaled_to_the_target_width_keeping_its_proportions(tmp_path: Path) -> None:
    data = png_to_webp(make_png(tmp_path / "card.png"))
    assert data[:4] == b"RIFF"
    assert data[8:12] == b"WEBP"
    with Image.open(BytesIO(data)) as result:
        assert result.format == "WEBP"
        assert result.size == (TARGET_WIDTH, 2000)


def test_a_narrower_card_is_never_enlarged(tmp_path: Path) -> None:
    data = png_to_webp(make_png(tmp_path / "card.png", (800, 1000)))
    with Image.open(BytesIO(data)) as result:
        assert result.size == (800, 1000)


def test_bytes_and_paths_give_the_same_result(tmp_path: Path) -> None:
    path = make_png(tmp_path / "card.png", (400, 500))
    assert png_to_webp(path) == png_to_webp(path.read_bytes())


def test_the_conversion_is_lossless(tmp_path: Path) -> None:
    data = png_to_webp(make_png(tmp_path / "card.png", (400, 500)))
    with Image.open(BytesIO(data)) as result:
        rgb = result.convert("RGB")
        assert rgb.getpixel((10, 10)) == INK
        assert rgb.getpixel((11, 10)) == BACKGROUND
        assert rgb.getpixel((399, 499)) == BACKGROUND


def test_a_custom_width_is_respected(tmp_path: Path) -> None:
    data = png_to_webp(make_png(tmp_path / "card.png", (400, 500)), width=200)
    with Image.open(BytesIO(data)) as result:
        assert result.size == (200, 250)


def test_data_that_is_not_an_image_is_an_error() -> None:
    with pytest.raises(ImageError, match="not a readable image"):
        png_to_webp(b"this is not a picture")


def test_a_width_below_one_is_refused(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="at least 1"):
        png_to_webp(make_png(tmp_path / "card.png", (20, 20)), width=0)
