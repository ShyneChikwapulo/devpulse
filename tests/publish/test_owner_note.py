from datetime import datetime, timedelta, timezone

import pytest

from devpulse.analysis.schema import AnalysisResult
from devpulse.core.note import MAX_NOTE_CHARS, owner_note
from devpulse.linkedin.service import build_text
from devpulse.publish.post_file import render_post
from tests.analysis.golden import analysis, two_sum_code
from tests.db.events import make_event

WHEN = datetime(2026, 12, 9, 10, 58, tzinfo=timezone(timedelta(hours=2)))
RESULT = AnalysisResult.model_validate(analysis())
CODE = two_sum_code()


def with_note(note_line: str) -> str:
    return f"{note_line}\n{CODE}"


@pytest.mark.parametrize(
    ("line", "expected"),
    [
        ("// note: tried a hash map first", "tried a hash map first"),
        ("# Note:   spaces   collapse", "spaces collapse"),
        ("-- NOTE: sql too", "sql too"),
        ("    // note: indented comment", "indented comment"),
    ],
)
def test_a_note_comment_is_found(line: str, expected: str) -> None:
    assert owner_note(f"{line}\nint x;") == expected


@pytest.mark.parametrize(
    "code",
    [
        "int x; // note: a trailing comment",
        "// notes: plural",
        "// note:",
        "// note:   ",
        "// a note: not at the start",
        "int x;",
    ],
)
def test_other_text_is_not_a_note(code: str) -> None:
    assert owner_note(code) is None


def test_several_note_lines_are_joined() -> None:
    assert owner_note("// note: first\nint x;\n// note: second") == "first second"


def test_a_long_note_is_cut_at_a_word_and_marked() -> None:
    note = owner_note("// note: " + "word " * 100)
    assert note is not None
    assert len(note) <= MAX_NOTE_CHARS
    assert note.endswith("word\u2026")


def test_the_portfolio_post_shows_the_note_after_the_caption() -> None:
    event = make_event(code=with_note("// note: went brute force first"))
    text = render_post(event, RESULT, WHEN, 1)
    caption = RESULT.caption.strip()
    assert f"{caption}\n\n**My note:** went brute force first\n\n" in text


def test_html_in_a_note_is_neutralised() -> None:
    event = make_event(code=with_note("// note: <b>bold</b> idea"))
    assert "**My note:** &lt;b>bold&lt;/b> idea" in render_post(event, RESULT, WHEN, 1)


def test_a_post_without_a_note_has_no_note_line() -> None:
    event = make_event(code=CODE)
    assert "My note" not in render_post(event, RESULT, WHEN, 1)
    assert "My note" not in build_text(event, RESULT, None)


def test_the_linkedin_text_shows_the_note_before_the_link() -> None:
    event = make_event(code=with_note("// note: went brute force first"))
    text = build_text(event, RESULT, "https://example.com/feed")
    assert "My note: went brute force first\n\nhttps://example.com/feed" in text
