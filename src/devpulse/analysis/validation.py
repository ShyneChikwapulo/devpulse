import re
from dataclasses import dataclass

from devpulse.analysis.schema import (
    MAX_TECHNIQUES,
    TECHNIQUES,
    AnalysisResult,
    ComplexityClaim,
    normalise_big_o,
)

MAX_CAPTION_CHARS = 280
MAX_HOOK_CHARS = 120
MIN_APPROACH_CHARS = 40
MIN_CAPITALISED_CHECK_WORDS = 6
MAX_CAPITALISED_SHARE = 0.5
LEADING_JUNK = frozenset(":;,.?)]}-*#>|")

_KNOWN = frozenset(TECHNIQUES)
_HYPHENATED = tuple(name for name in TECHNIQUES if "-" in name)
_I_FORMS = re.compile(r"\bI(?:'m|'ve|'ll|'d)?\b")
_MY_FORMS = re.compile(r"\b(?:me|my|mine)\b", re.IGNORECASE)
_SENTENCE_END = re.compile(r"(?<=[.?])\s")
_WORD = re.compile(r"[A-Za-z][A-Za-z'-]{2,}")
_EXPERIENCE = re.compile(
    r"\b(?:struggl\w*|hours?|minutes?|finally|spent|stuck|proud|excited|enjoy\w*|"
    r"learn(?:ed|t)|realis\w*|realiz\w*)\b|\btook me\b",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class Review:
    result: AnalysisResult
    reasons: tuple[str, ...]


def _check_claim(label: str, claim: ComplexityClaim, lines: list[str]) -> list[str]:
    problems: list[str] = []
    try:
        normalise_big_o(claim.big_o)
    except ValueError:
        problems.append(
            f"the {label} complexity {claim.big_o!r} is not a readable Big-O expression"
        )
    if not claim.explanation.strip():
        problems.append(f"the {label} complexity has no explanation")
    if not claim.evidence_lines:
        problems.append(f"the {label} complexity cites no lines of code")
        return problems
    outside = sorted({number for number in claim.evidence_lines if not 1 <= number <= len(lines)})
    if outside:
        listed = ", ".join(str(number) for number in outside)
        problems.append(
            f"the {label} complexity cites line(s) {listed}, but the code has {len(lines)} lines"
        )
    elif all(not lines[number - 1].strip() for number in claim.evidence_lines):
        problems.append(f"the {label} complexity cites only blank lines")
    return problems


def _clean_techniques(raw: list[str]) -> list[str]:
    cleaned: list[str] = []
    for item in raw:
        name = re.sub(r"[\s_]+", "-", item.strip().lower())
        if name in _KNOWN and name not in cleaned:
            cleaned.append(name)
    return cleaned[:MAX_TECHNIQUES]


def _check_voice(caption: str) -> list[str]:
    problems: list[str] = []
    if not (_I_FORMS.search(caption) or _MY_FORMS.search(caption)):
        problems.append("the caption is not in first person")
    hook = _SENTENCE_END.split(caption, maxsplit=1)[0]
    if len(hook) > MAX_HOOK_CHARS:
        problems.append(
            f"the caption's first sentence is {len(hook)} characters, over {MAX_HOOK_CHARS}"
        )
    if not caption.endswith("?"):
        problems.append("the caption does not end with a question")
    claimed = _EXPERIENCE.search(caption)
    if claimed:
        problems.append(
            f"the caption claims experience ({claimed.group(0)!r}), which the code cannot show"
        )
    return problems


def _check_approach_text(approach: str) -> list[str]:
    text = approach.strip()
    if not text:
        return []
    problems: list[str] = []
    if text[0] in LEADING_JUNK:
        problems.append("the approach text starts with punctuation, so it may be corrupted")
    words = _WORD.findall(text)
    if len(words) >= MIN_CAPITALISED_CHECK_WORDS:
        capitalised = sum(1 for word in words if word[0].isupper())
        if capitalised / len(words) > MAX_CAPITALISED_SHARE:
            problems.append(
                "the approach text is mostly capitalised words, so it may be badly written"
            )
    return problems


def review_analysis(result: AnalysisResult, code: str) -> Review:
    """Check a model's analysis against the code with fixed rules and return the cleaned result.

    Any reason makes the post need a human review. The checks do not judge whether the
    explanation is right. They only catch answers that are malformed, unsupported or suspicious.
    """
    lines = code.split("\n")
    reasons: list[str] = []
    reasons += _check_claim("time", result.time_complexity, lines)
    reasons += _check_claim("space", result.space_complexity, lines)
    techniques = _clean_techniques(result.techniques)
    if not techniques:
        reasons.append("none of the suggested techniques is recognised")
    if result.approach != result.approach.lstrip():
        reasons.append("the approach text starts with stray whitespace, so it may be corrupted")
    reasons += _check_approach_text(result.approach)
    prose = " ".join(
        [
            result.approach,
            result.caption,
            result.time_complexity.explanation,
            result.space_complexity.explanation,
        ]
    ).lower()
    stray = [name for name in _HYPHENATED if name in prose and name not in techniques]
    if stray:
        reasons.append(
            f"the explanation mentions {', '.join(stray)}, which is not in the technique list"
        )
    if len(result.approach.strip()) < MIN_APPROACH_CHARS:
        reasons.append("the approach explanation is too short to be useful")
    caption = result.caption.strip()
    if not caption:
        reasons.append("the caption is empty")
    elif len(caption) > MAX_CAPTION_CHARS:
        reasons.append(f"the caption is {len(caption)} characters, over {MAX_CAPTION_CHARS}")
    if caption:
        reasons += _check_voice(caption)
    if result.confidence == "low":
        reasons.append("the model reported low confidence")
    reasons += [
        f"the model raised a concern: {concern.strip()}"
        for concern in result.concerns
        if concern.strip()
    ]
    cleaned = result.model_copy(
        update={"techniques": techniques, "caption": caption, "approach": result.approach.strip()}
    )
    return Review(cleaned, tuple(reasons))


def compare_complexity(label: str, first: ComplexityClaim, second: ComplexityClaim) -> str | None:
    """Return a reason when two opinions disagree on a complexity, otherwise None."""
    try:
        expected = normalise_big_o(first.big_o)
    except ValueError:
        return None
    try:
        other = normalise_big_o(second.big_o)
    except ValueError:
        return f"the second opinion on {label} complexity, {second.big_o!r}, is not readable"
    if expected != other:
        return (
            f"the two opinions disagree on {label} complexity: "
            f"{first.big_o!r} against {second.big_o!r}"
        )
    return None
