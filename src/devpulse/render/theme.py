from collections.abc import Mapping
from dataclasses import dataclass


@dataclass(frozen=True)
class Theme:
    name: str
    background: str
    grid_line: str
    ink: str
    panel: str
    panel_outline: str
    code_colors: Mapping[str, str]
    difficulty_colors: Mapping[str, str]


REFERENCE = Theme(
    name="reference",
    background="#f6f0e0",
    grid_line="#e5dbc0",
    ink="#1a1a2e",
    panel="#0f1020",
    panel_outline="#0f1020",
    code_colors={
        "plain": "#f2f2f2",
        "keyword": "#e8e58a",
        "constant": "#b5e35a",
        "builtin_type": "#f2f2f2",
        "type": "#8fb0dc",
        "function": "#f28a2e",
        "name": "#f28a2e",
        "number": "#b5e35a",
        "string": "#b5e35a",
        "comment": "#7e86a8",
        "operator": "#f2f2f2",
        "punctuation": "#f2f2f2",
    },
    difficulty_colors={"Easy": "#4cc77a", "Medium": "#ffb020", "Hard": "#f0605d"},
)
