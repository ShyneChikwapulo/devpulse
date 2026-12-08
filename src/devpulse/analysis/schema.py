import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

TECHNIQUES: tuple[str, ...] = (
    "array",
    "string",
    "hash-map",
    "hash-set",
    "two-pointers",
    "sliding-window",
    "binary-search",
    "sorting",
    "brute-force",
    "recursion",
    "iteration",
    "dynamic-programming",
    "greedy",
    "backtracking",
    "stack",
    "queue",
    "heap",
    "linked-list",
    "tree",
    "graph",
    "bfs",
    "dfs",
    "math",
    "bit-manipulation",
    "prefix-sum",
    "simulation",
    "divide-and-conquer",
    "trie",
    "union-find",
)
MAX_TECHNIQUES = 5
MAX_BIG_O_CHARS = 40

_SYMBOLS = {"\u00b2": "^2", "\u00b3": "^3", "\u00d7": "*", "\u00b7": "*"}
_BIG_O = re.compile(r"^o\((?P<body>.+)\)$")
_BODY = re.compile(r"^[a-z0-9+*^/().,-]+$")
_LOG_CALL = re.compile(r"log\(([a-z0-9]+)\)")
_LOG_BASE = re.compile(r"(?:log|lg|ln)\d*")


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore")


class ComplexityClaim(_Model):
    big_o: str = Field(description="Big-O such as O(n), O(n^2) or O(m + n)")
    explanation: str = Field(
        description="Why the code has this complexity, in one or two sentences"
    )
    evidence_lines: list[int] = Field(
        description="Line numbers from the numbered listing that justify the claim"
    )


class AnalysisResult(_Model):
    approach_name: str = Field(description="Short name of the approach, such as Brute force")
    approach: str = Field(description="What this code does, step by step, with its trade-offs")
    time_complexity: ComplexityClaim
    space_complexity: ComplexityClaim
    techniques: list[str] = Field(description="Techniques used, chosen only from the allowed list")
    caption: str = Field(description="Factual caption of at most 280 characters")
    confidence: Literal["high", "medium", "low"]
    concerns: list[str] = Field(description="Anything doubtful or wrong, or an empty list")


class ComplexityOpinion(_Model):
    time_complexity: ComplexityClaim
    space_complexity: ComplexityClaim


def normalise_big_o(text: str) -> str:
    """Return a canonical form of a Big-O claim so that two spellings can be compared.

    Case, spaces, superscripts, multiplication signs, log(n) and the order of summed terms are
    ignored. Raises ValueError when the text is not a readable O(...) expression.
    """
    value = text.strip().lower()
    for symbol, replacement in _SYMBOLS.items():
        value = value.replace(symbol, replacement)
    value = re.sub(r"\s+", "", value)
    match = _BIG_O.match(value)
    if match is None:
        raise ValueError(f"{text!r} is not written as O(...)")
    body = match["body"]
    if len(body) > MAX_BIG_O_CHARS or _BODY.match(body) is None:
        raise ValueError(f"{text!r} is not a readable Big-O expression")
    body = _LOG_BASE.sub("log", body)
    body = _LOG_CALL.sub(r"log\1", body)
    if "(" not in body:
        terms = body.split("+")
        if "" in terms:
            raise ValueError(f"{text!r} has an empty term")
        body = "+".join(sorted(terms))
    return f"o({body})"


def inline_definitions(schema: dict[str, Any]) -> dict[str, Any]:
    """Replace every $ref in a JSON schema with the definition it points to."""
    definitions: dict[str, Any] = schema.get("$defs", {})

    def resolve(node: Any) -> Any:
        if isinstance(node, dict):
            siblings = {key: resolve(value) for key, value in node.items() if key != "$ref"}
            if "$ref" in node:
                name = str(node["$ref"]).rsplit("/", 1)[-1]
                return {**resolve(definitions[name]), **siblings}
            return {key: value for key, value in siblings.items() if key != "$defs"}
        if isinstance(node, list):
            return [resolve(item) for item in node]
        return node

    resolved = resolve(schema)
    if not isinstance(resolved, dict):
        raise TypeError("a JSON schema must be an object")
    return resolved


def analysis_schema() -> dict[str, Any]:
    return inline_definitions(AnalysisResult.model_json_schema())


def opinion_schema() -> dict[str, Any]:
    return inline_definitions(ComplexityOpinion.model_json_schema())
