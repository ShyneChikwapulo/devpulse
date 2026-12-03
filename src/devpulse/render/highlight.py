from dataclasses import dataclass

from pygments import lex
from pygments.lexer import Lexer
from pygments.lexers import get_lexer_by_name
from pygments.lexers.special import TextLexer
from pygments.token import (
    Comment,
    Keyword,
    Name,
    Number,
    Operator,
    Punctuation,
    String,
    _TokenType,
)
from pygments.util import ClassNotFound

KINDS = (
    "plain",
    "keyword",
    "constant",
    "builtin_type",
    "type",
    "function",
    "name",
    "number",
    "string",
    "comment",
    "operator",
    "punctuation",
)


class HighlightError(ValueError):
    """Raised if highlighting would change the code."""


@dataclass(frozen=True)
class Token:
    kind: str
    text: str
    ligatures: bool = True


_KIND_BY_PARENT: tuple[tuple[_TokenType, str], ...] = (
    (Comment, "comment"),
    (Keyword.Constant, "constant"),
    (Keyword.Type, "builtin_type"),
    (Keyword, "keyword"),
    (Name.Class, "type"),
    (Name.Namespace, "type"),
    (Name.Function, "function"),
    (Name, "name"),
    (Number, "number"),
    (String, "string"),
    (Operator, "operator"),
    (Punctuation, "punctuation"),
)


def _within(token_type: _TokenType, parent: _TokenType) -> bool:
    return token_type[: len(parent)] == parent


def kind_of(token_type: _TokenType) -> str:
    for parent, kind in _KIND_BY_PARENT:
        if _within(token_type, parent):
            return kind
    return "plain"


def _lexer(language: str) -> Lexer:
    options = {"stripnl": False, "stripall": False, "ensurenl": False}
    try:
        return get_lexer_by_name(language, **options)
    except ClassNotFound:
        return TextLexer(**options)


def highlight(code: str, language: str) -> tuple[tuple[Token, ...], ...]:
    """Split code into lines of classified tokens without changing a single character.

    Unknown languages fall back to plain text. If the tokens do not rebuild the original
    lines exactly, HighlightError is raised instead of returning altered code.
    """
    lines: list[list[Token]] = [[]]
    for token_type, value in lex(code, _lexer(language)):
        kind = kind_of(token_type)
        for index, part in enumerate(value.split("\n")):
            if index:
                lines.append([])
            if part:
                lines[-1].append(Token(kind, part))
    result = tuple(tuple(line) for line in lines)
    rebuilt = ["".join(token.text for token in line) for line in result]
    if rebuilt != code.split("\n"):
        raise HighlightError("the highlighter changed the code")
    return result
