from datetime import datetime, timedelta, timezone
from io import BytesIO

import pytest
from PIL import Image

from devpulse.analysis.schema import AnalysisResult
from devpulse.publish.bundle import build_bundle
from devpulse.publish.errors import (
    PostNotPublishable,
    PublishRejected,
    PublishUnavailable,
)
from devpulse.publish.post_file import render_post
from devpulse.render.pages import plan_pages
from devpulse.render.png import RasterError
from tests.analysis.golden import analysis, two_sum_code
from tests.db.events import make_event
from tests.publish.fakes import FakeRasterizer

WHEN = datetime(2026, 12, 9, 11, 8, 20, tzinfo=timezone(timedelta(hours=2)))
RESULT = AnalysisResult.model_validate(analysis())
EVENT = make_event(code=two_sum_code())


def long_code(lines: int) -> str:
    return "\n".join(f"int value{index} = {index};" for index in range(lines))


def test_one_card_gives_the_markdown_first_and_then_the_image() -> None:
    rasterizer = FakeRasterizer()
    bundle = build_bundle(EVENT, RESULT, WHEN, rasterizer)
    assert [file.path for file in bundle.files] == [
        "src/content/feed/2026-12-09-leetcode-0001-two-sum-csharp.md",
        "public/feed/leetcode-0001-two-sum-csharp-1.webp",
    ]
    assert bundle.files[0].content.decode("utf-8") == render_post(EVENT, RESULT, WHEN, 1)
    assert len(rasterizer.calls) == 1
    assert "Two Sum" in rasterizer.calls[0]


def test_the_image_is_a_lossless_webp_scaled_to_the_portfolio_width() -> None:
    bundle = build_bundle(EVENT, RESULT, WHEN, FakeRasterizer())
    data = bundle.files[1].content
    assert data[:4] == b"RIFF"
    assert data[8:12] == b"WEBP"
    with Image.open(BytesIO(data)) as image:
        assert image.size == (1600, 2000)


def test_a_long_solution_gets_a_card_and_a_file_for_every_page() -> None:
    event = make_event(code=long_code(100))
    pages = len(plan_pages(event.submission.code.split("\n")).pages)
    assert 2 <= pages <= 8
    rasterizer = FakeRasterizer()
    bundle = build_bundle(event, RESULT, WHEN, rasterizer)
    assert len(rasterizer.calls) == pages
    assert len(bundle.paths.images) == pages
    assert len(bundle.files) == 1 + pages
    markdown = bundle.files[0].content.decode("utf-8")
    assert f"![Code, page {pages} of {pages}]" in markdown
    assert "-1.webp)" not in markdown.split("---\n", 2)[2]


def test_code_that_cannot_fit_on_any_card_is_a_permanent_problem() -> None:
    event = make_event(code=long_code(5000))
    with pytest.raises(PostNotPublishable, match="cannot be shown on cards") as caught:
        build_bundle(event, RESULT, WHEN, FakeRasterizer())
    assert isinstance(caught.value, PublishRejected)


@pytest.mark.parametrize(
    "error", [RasterError("the fonts did not load"), FileNotFoundError("no Chrome")]
)
def test_a_browser_failure_is_worth_trying_again(error: Exception) -> None:
    with pytest.raises(PublishUnavailable, match="could not render card 1"):
        build_bundle(EVENT, RESULT, WHEN, FakeRasterizer(error=error))


def test_an_unreadable_image_from_the_browser_is_worth_trying_again() -> None:
    with pytest.raises(PublishUnavailable, match="not a readable image"):
        build_bundle(EVENT, RESULT, WHEN, FakeRasterizer(content=b"garbage"))
