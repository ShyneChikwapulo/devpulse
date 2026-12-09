from io import BytesIO
from pathlib import Path

from PIL import Image, UnidentifiedImageError

TARGET_WIDTH = 1600


class ImageError(ValueError):
    """The data is not an image that can be converted."""


def png_to_webp(source: bytes | Path, *, width: int = TARGET_WIDTH) -> bytes:
    """Convert a rendered card to lossless WebP, scaled down to at most the given width.

    Cards are flat colours and small text, so lossless stays crisp and is still small. A card
    that is already narrower than the width is never enlarged, and proportions are kept.
    """
    if width < 1:
        raise ValueError("width must be at least 1")
    data = source.read_bytes() if isinstance(source, Path) else source
    try:
        with Image.open(BytesIO(data)) as opened:
            image = opened.convert("RGB")
    except (UnidentifiedImageError, OSError) as error:
        raise ImageError("the data is not a readable image") from error
    if image.width > width:
        height = max(1, round(image.height * width / image.width))
        image = image.resize((width, height), Image.Resampling.LANCZOS)
    buffer = BytesIO()
    image.save(buffer, "WEBP", lossless=True, method=6)
    return buffer.getvalue()
