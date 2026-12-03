import base64
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from devpulse.core.events import SolutionEvent
from devpulse.render.canvas import HEIGHT_PX, WIDTH_PX
from devpulse.render.highlight import highlight
from devpulse.render.layout import compute_layout
from devpulse.render.ligatures import break_ligatures
from devpulse.render.theme import REFERENCE, Theme

_PACKAGE = Path(__file__).parent
_FONT_DIR = _PACKAGE / "assets" / "fonts"
_ENVIRONMENT = Environment(
    loader=FileSystemLoader(_PACKAGE / "templates"),
    autoescape=True,
    undefined=StrictUndefined,
)

TITLE_LINE_WIDTH_PX = 840

LANGUAGE_LABELS = {
    "c": "C",
    "cpp": "C++",
    "csharp": "C#",
    "dart": "Dart",
    "go": "Go",
    "java": "Java",
    "javascript": "JavaScript",
    "kotlin": "Kotlin",
    "php": "PHP",
    "python": "Python",
    "ruby": "Ruby",
    "rust": "Rust",
    "scala": "Scala",
    "swift": "Swift",
    "typescript": "TypeScript",
}


@dataclass(frozen=True)
class Branding:
    handle: str = "ShyneChikwapulo"


@cache
def _font_uri(file_name: str) -> str:
    encoded = base64.b64encode((_FONT_DIR / file_name).read_bytes()).decode("ascii")
    return f"data:font/woff2;base64,{encoded}"


def title_font_px(title: str) -> int:
    """Pick a title size that keeps titles of up to 80 characters within two lines."""
    length = len(title)
    if length <= 26:
        return 52
    if length <= 29:
        return 46
    if length <= 34:
        return 40
    return 34


def render_html(
    event: SolutionEvent, *, theme: Theme = REFERENCE, branding: Branding | None = None
) -> str:
    """Render the post card as one self-contained HTML document.

    The code shown is the event's normalised code, character for character. Everything that
    comes from the event is escaped by the template. Raises CodeDoesNotFit if the code is too
    large for the card. The card also measures itself in the browser and reports through
    data attributes whether its fonts loaded and whether its content fits the canvas.
    """
    branding = branding or Branding()
    code = event.submission.code
    layout = compute_layout(code.split("\n"))
    difficulty = event.problem.difficulty
    template = _ENVIRONMENT.get_template("post.html.j2")
    return template.render(
        title=event.problem.title,
        title_px=title_font_px(event.problem.title),
        number=event.problem.number,
        difficulty=difficulty.value if difficulty else None,
        difficulty_color=theme.difficulty_colors[difficulty.value] if difficulty else None,
        language_label=LANGUAGE_LABELS.get(
            event.submission.language, event.submission.language.title()
        ),
        lines=break_ligatures(highlight(code, event.submission.language)),
        layout=layout,
        theme=theme,
        handle=branding.handle,
        canvas_width=WIDTH_PX,
        canvas_height=HEIGHT_PX,
        font_regular_uri=_font_uri("FiraCode-Regular.woff2"),
        font_bold_uri=_font_uri("FiraCode-Bold.woff2"),
    )
