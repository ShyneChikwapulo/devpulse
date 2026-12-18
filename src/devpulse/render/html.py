import base64
from dataclasses import dataclass
from functools import cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, StrictUndefined

from devpulse.core.events import SolutionEvent
from devpulse.render.canvas import HEIGHT_PX, WIDTH_PX
from devpulse.render.highlight import highlight
from devpulse.render.layout import CodeDoesNotFit
from devpulse.render.ligatures import break_ligatures
from devpulse.render.pages import plan_pages
from devpulse.render.theme import REFERENCE, Theme

_PACKAGE = Path(__file__).parent
_FONT_DIR = _PACKAGE / "assets" / "fonts"
_IMAGE_DIR = _PACKAGE / "assets" / "images"
_ICON_DIR = _PACKAGE / "assets" / "icons"
_ENVIRONMENT = Environment(
    loader=FileSystemLoader(_PACKAGE / "templates"),
    autoescape=True,
    undefined=StrictUndefined,
)

TITLE_LINE_WIDTH_PX = 644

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


LANGUAGE_ICONS = {"csharp": "csharp.svg", "python": "python.svg", "python3": "python.svg"}


@dataclass(frozen=True)
class Branding:
    name: str = "Shine Chikwapulo"


@cache
def _font_uri(file_name: str) -> str:
    encoded = base64.b64encode((_FONT_DIR / file_name).read_bytes()).decode("ascii")
    return f"data:font/woff2;base64,{encoded}"


@cache
def _image_uri(file_name: str) -> str:
    encoded = base64.b64encode((_IMAGE_DIR / file_name).read_bytes()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


@cache
def _icon_uri(file_name: str) -> str:
    encoded = base64.b64encode((_ICON_DIR / file_name).read_bytes()).decode("ascii")
    return f"data:image/svg+xml;base64,{encoded}"


def language_icon_uri(language: str) -> str | None:
    """The logo of a language as a data address, or None when there is none for it."""
    file_name = LANGUAGE_ICONS.get(language)
    return _icon_uri(file_name) if file_name else None


def title_font_px(title: str) -> int:
    """Pick a title size: one line up to 30 characters, at most two lines up to 80."""
    length = len(title)
    if length <= 20:
        return 52
    if length <= 22:
        return 46
    if length <= 26:
        return 40
    if length <= 60:
        return 34
    if length <= 68:
        return 30
    return 24


def render_cards(
    event: SolutionEvent, *, theme: Theme = REFERENCE, branding: Branding | None = None
) -> tuple[str, ...]:
    """Render a solution as one or more self-contained HTML cards.

    Together the cards show the event's normalised code, line for line and character for
    character, at one font size. Everything that comes from the event is escaped by the
    template. Raises CodeDoesNotFit if the code cannot be shown at a readable size. Each card
    also measures itself in the browser and reports through data attributes whether its fonts
    loaded and whether its content fits the canvas.
    """
    branding = branding or Branding()
    code = event.submission.code
    plan = plan_pages(code.split("\n"))
    lines = break_ligatures(highlight(code, event.submission.language))
    difficulty = event.problem.difficulty
    template = _ENVIRONMENT.get_template("post.html.j2")
    total = len(plan.pages)
    cards: list[str] = []
    start = 0
    for number, page in enumerate(plan.pages, start=1):
        end = start + len(page)
        cards.append(
            template.render(
                title=event.problem.title,
                title_px=title_font_px(event.problem.title),
                number=event.problem.number,
                difficulty=difficulty.value if difficulty else None,
                difficulty_color=theme.difficulty_colors[difficulty.value] if difficulty else None,
                language_label=LANGUAGE_LABELS.get(
                    event.submission.language, event.submission.language.title()
                ),
                icon_uri=language_icon_uri(event.submission.language),
                page_label=f"{number}/{total}" if total > 1 else "",
                lines=lines[start:end],
                layout=plan.layout,
                theme=theme,
                name=branding.name,
                character_uri=_image_uri("character.png"),
                avatar_uri=_image_uri("avatar.png"),
                canvas_width=WIDTH_PX,
                canvas_height=HEIGHT_PX,
                font_regular_uri=_font_uri("FiraCode-Regular.woff2"),
                font_bold_uri=_font_uri("FiraCode-Bold.woff2"),
            )
        )
        start = end
    return tuple(cards)


def render_html(
    event: SolutionEvent, *, theme: Theme = REFERENCE, branding: Branding | None = None
) -> str:
    """Render a solution that fits one card. Use render_cards when it may need several."""
    cards = render_cards(event, theme=theme, branding=branding)
    if len(cards) != 1:
        raise CodeDoesNotFit(f"this solution needs {len(cards)} cards; use render_cards")
    return cards[0]
