from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
import yaml

from devpulse.analysis.schema import AnalysisResult
from devpulse.core.events import SolutionEvent
from devpulse.publish.post_file import (
    PostPaths,
    language_name,
    neutralise_html,
    plan_paths,
    render_post,
    tags_for,
)
from tests.analysis.golden import analysis, two_sum_code
from tests.db.events import make_event

SAST = timezone(timedelta(hours=2))
WHEN = datetime(2026, 12, 9, 10, 58, tzinfo=SAST)
EVENT = make_event(code=two_sum_code())
RESULT = AnalysisResult.model_validate(analysis())
COMMIT = "0123456789abcdef0123456789abcdef01234567"


def split(text: str) -> tuple[dict[str, Any], str]:
    lines = text.split("\n")
    assert lines[0] == "---"
    end = lines.index("---", 1)
    meta = yaml.safe_load("\n".join(lines[1:end]))
    assert isinstance(meta, dict)
    return meta, "\n".join(lines[end + 1 :])


def with_problem(event: SolutionEvent, **changes: Any) -> SolutionEvent:
    return event.model_copy(update={"problem": event.problem.model_copy(update=changes)})


def test_the_frontmatter_has_the_portfolio_fields_in_order() -> None:
    text = render_post(EVENT, RESULT, WHEN, 1)
    lines = text.split("\n")
    assert lines[:8] == [
        "---",
        "date: 2026-12-09T10:58:00+02:00",
        'title: "LeetCode 1: Two Sum"',
        'tags: ["LeetCode", "C#", "Array", "Hash Table"]',
        'image: "/feed/leetcode-0001-two-sum-csharp-1.webp"',
        'imageAlt: "Code card for LeetCode 1, Two Sum, solved in C#"',
        "---",
        "",
    ]
    meta, _ = split(text)
    assert set(meta) == {"date", "title", "tags", "image", "imageAlt"}
    assert meta["title"] == "LeetCode 1: Two Sum"
    assert meta["tags"] == ["LeetCode", "C#", "Array", "Hash Table"]
    assert meta["image"] == "/feed/leetcode-0001-two-sum-csharp-1.webp"


def test_awkward_characters_in_a_title_or_tag_survive_a_real_yaml_parser() -> None:
    title = "He said \"hi\": #1 [x] {y} 'z' \\ done"
    topics = ("C# & more", 'Say "x"', "a: b")
    event = with_problem(EVENT, title=title, topics=topics)
    meta, _ = split(render_post(event, RESULT, WHEN, 1))
    assert meta["title"] == f"LeetCode 1: {title}"
    assert meta["tags"] == ["LeetCode", "C#", *topics]


def test_line_breaks_in_a_title_cannot_split_the_frontmatter() -> None:
    event = with_problem(EVENT, title="Two\nSum\r\n---\nevil: yes")
    meta, _ = split(render_post(event, RESULT, WHEN, 1))
    assert meta["title"] == "LeetCode 1: Two Sum --- evil: yes"
    assert set(meta) == {"date", "title", "tags", "image", "imageAlt"}


def test_the_body_has_the_caption_the_approach_the_cost_and_links_in_that_order() -> None:
    _, body = split(render_post(EVENT, RESULT, WHEN, 1))
    source = f"https://github.com/ShyneChikwapulo/leetcode-solutions/blob/{COMMIT}/"
    expected = [
        RESULT.caption,
        RESULT.approach,
        "**Time** `O(n^2)` · **Space** `O(1)`",
        "[Problem on LeetCode](https://leetcode.com/problems/two-sum)",
        f"[Solution on GitHub]({source}0001-two-sum/0001-two-sum.cs)",
    ]
    positions = [body.index(part) for part in expected]
    assert positions == sorted(positions)


def test_later_pages_come_first_in_the_body_under_the_card() -> None:
    text = render_post(EVENT, RESULT, WHEN, 3)
    meta, body = split(text)
    assert meta["image"] == "/feed/leetcode-0001-two-sum-csharp-1.webp"
    second = "![Code, page 2 of 3](/feed/leetcode-0001-two-sum-csharp-2.webp)"
    third = "![Code, page 3 of 3](/feed/leetcode-0001-two-sum-csharp-3.webp)"
    assert body.index(second) < body.index(third) < body.index(RESULT.caption)
    assert "csharp-1.webp" not in body


def test_text_cannot_inject_markup_but_inline_code_is_kept() -> None:
    result = RESULT.model_copy(
        update={
            "caption": "<img src=x onerror=alert(1)> done",
            "approach": "It checks `List<int>` and x < 0 then <b>bold</b>.",
        }
    )
    text = render_post(EVENT, result, WHEN, 1)
    assert "<img" not in text
    assert "&lt;img src=x onerror=alert(1)>" in text
    assert "`List<int>`" in text
    assert "x &lt; 0 then &lt;b>bold&lt;/b>" in text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("<script>alert(1)</script>", "&lt;script>alert(1)&lt;/script>"),
        ("use `List<int>` here", "use `List<int>` here"),
        ("`a<b` then <i>x</i>", "`a<b` then &lt;i>x&lt;/i>"),
        ("nothing to change", "nothing to change"),
        ("", ""),
    ],
)
def test_neutralising_html(text: str, expected: str) -> None:
    assert neutralise_html(text) == expected


def test_a_complexity_cannot_break_out_of_its_code_span() -> None:
    claim = RESULT.time_complexity.model_copy(update={"big_o": "O(n)\n`x`"})
    text = render_post(EVENT, RESULT.model_copy(update={"time_complexity": claim}), WHEN, 1)
    assert "**Time** `O(n) x` ·" in text


@pytest.mark.parametrize(
    "url",
    ["https://evil.example/problems/x", "https://leetcode.com/a b", "https://leetcode.com/a)b"],
)
def test_only_a_clean_leetcode_link_is_used(url: str) -> None:
    text = render_post(with_problem(EVENT, url=url), RESULT, WHEN, 1)
    assert "Problem on LeetCode" not in text
    assert "[Solution on GitHub](" in text


def test_the_paths_follow_the_portfolio_layout() -> None:
    assert plan_paths(EVENT, WHEN, 2) == PostPaths(
        markdown="src/content/feed/2026-12-09-leetcode-0001-two-sum-csharp.md",
        images=(
            "public/feed/leetcode-0001-two-sum-csharp-1.webp",
            "public/feed/leetcode-0001-two-sum-csharp-2.webp",
        ),
    )


def test_each_language_has_its_own_files() -> None:
    event = make_event(code="print(1)", language="python")
    assert plan_paths(event, WHEN, 1).markdown.endswith("-leetcode-0001-two-sum-python.md")


def test_the_date_in_the_file_name_is_the_local_date() -> None:
    late = datetime(2026, 12, 10, 1, 30, tzinfo=SAST)
    assert plan_paths(EVENT, late, 1).markdown.startswith("src/content/feed/2026-12-10-")


def test_a_time_without_a_timezone_and_an_empty_post_are_refused() -> None:
    with pytest.raises(ValueError, match="timezone"):
        render_post(EVENT, RESULT, datetime(2026, 12, 9, 10, 58), 1)
    with pytest.raises(ValueError, match="at least one card"):
        plan_paths(EVENT, WHEN, 0)


@pytest.mark.parametrize(
    ("slug", "name"),
    [
        ("csharp", "C#"),
        ("cpp", "C++"),
        ("python3", "Python"),
        ("JAVASCRIPT", "JavaScript"),
        ("zig", "Zig"),
    ],
)
def test_language_names(slug: str, name: str) -> None:
    assert language_name(slug) == name


def test_tags_drop_repeats_ignoring_case() -> None:
    event = with_problem(EVENT, topics=("leetcode", "c#", "Array", "array", "Math"))
    assert tags_for(event) == ["LeetCode", "C#", "Array", "Math"]
