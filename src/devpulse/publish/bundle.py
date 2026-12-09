import tempfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from devpulse.analysis.schema import AnalysisResult
from devpulse.core.events import SolutionEvent
from devpulse.publish.errors import PostNotPublishable, PublishUnavailable
from devpulse.publish.images import ImageError, png_to_webp
from devpulse.publish.model import PublishFile
from devpulse.publish.post_file import PostPaths, plan_paths, render_post
from devpulse.render.html import render_cards
from devpulse.render.layout import CodeDoesNotFit
from devpulse.render.png import RasterError, Rasterizer


@dataclass(frozen=True)
class PostBundle:
    """Everything one post adds to the portfolio: the markdown first, then each card."""

    paths: PostPaths
    files: tuple[PublishFile, ...]


def build_bundle(
    event: SolutionEvent,
    result: AnalysisResult,
    published_at: datetime,
    rasterizer: Rasterizer,
) -> PostBundle:
    """Render a post's cards, convert them to WebP and write its markdown.

    Code that cannot be shown on cards at a readable size is a permanent problem with the post.
    A browser or image failure is reported as unavailable, because trying again may work.
    """
    try:
        cards = render_cards(event)
    except CodeDoesNotFit as error:
        raise PostNotPublishable(f"the code cannot be shown on cards: {error}") from error
    paths = plan_paths(event, published_at, len(cards))
    images: list[bytes] = []
    with tempfile.TemporaryDirectory(prefix="devpulse-card-") as work:
        for number, html in enumerate(cards, start=1):
            target = Path(work) / f"card-{number}.png"
            try:
                rasterizer.rasterize(html, target)
                images.append(png_to_webp(target))
            except (RasterError, FileNotFoundError, ImageError) as error:
                raise PublishUnavailable(f"could not render card {number}: {error}") from error
    markdown = render_post(event, result, published_at, len(cards)).encode("utf-8")
    files = (
        PublishFile(paths.markdown, markdown),
        *(PublishFile(path, data) for path, data in zip(paths.images, images, strict=True)),
    )
    return PostBundle(paths=paths, files=files)
