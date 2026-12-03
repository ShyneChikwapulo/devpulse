import base64
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from devpulse.core.events import SolutionEvent
from devpulse.render.highlight import highlight
from devpulse.render.layout import compute_layout
from devpulse.render.theme import REFERENCE, Theme

_PACKAGE = Path(__file__).parent
_FONT_PATH = _PACKAGE / "assets" / "fonts" / "FiraCode-Regular.woff2"
_ENVIRONMENT = Environment(
    loader=FileSystemLoader(_PACKAGE / "templates"),
    autoescape=True,
    undefined=StrictUndefined,
)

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
def _font_uri() -> str:
    encoded = base64.b64encode(_FONT_PATH.read_bytes()).decode("ascii")
    return f"data:font/woff2;base64,{encoded}"


def render_html(
    event: SolutionEvent, *, theme: Theme = REFERENCE, branding: Branding | None = None
) -> str:
    """Render the post card as one self-contained HTML document.

    The code shown is the event's normalised code, character for character. Everything that
    comes from the event is escaped by the template. Raises CodeDoesNotFit if the code is too
    large for the card.
    """
    branding = branding or Branding()
    code = event.submission.code
    layout = compute_layout(code.split("\n"))
    difficulty = event.problem.difficulty
    template = _ENVIRONMENT.get_template("post.html.j2")
    return template.render(
        title=event.problem.title,
        number=event.problem.number,
        difficulty=difficulty.value if difficulty else None,
        difficulty_color=theme.difficulty_colors[difficulty.value] if difficulty else None,
        language_label=LANGUAGE_LABELS.get(
            event.submission.language, event.submission.language.title()
        ),
        lines=highlight(code, event.submission.language),
        layout=layout,
        theme=theme,
        handle=branding.handle,
        font_uri=_font_uri(),
    )
