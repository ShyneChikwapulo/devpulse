from collections.abc import Sequence
from dataclasses import dataclass
from enum import StrEnum

from pydantic import BaseModel, ValidationError

from devpulse.analysis.prompt import PROMPT_VERSION, build_analysis_request, build_opinion_request
from devpulse.analysis.providers import LLMProvider, ProviderError, ProviderReply, ProviderRequest
from devpulse.analysis.schema import AnalysisResult, ComplexityOpinion
from devpulse.analysis.validation import compare_complexity, review_analysis
from devpulse.core.events import SolutionEvent

READ_ATTEMPTS = 2


class Verdict(StrEnum):
    READY = "ready"
    NEEDS_REVIEW = "needs_review"


@dataclass(frozen=True)
class AnalysisOutcome:
    verdict: Verdict
    result: AnalysisResult | None
    reasons: tuple[str, ...]
    provider: str
    model: str
    prompt_version: str
    input_tokens: int | None
    output_tokens: int | None


def _strip_fence(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.split("\n")
        if len(lines) >= 2 and lines[-1].strip() == "```":
            return "\n".join(lines[1:-1])
    return stripped


def _parse[T: BaseModel](text: str, model_type: type[T]) -> T | None:
    try:
        return model_type.model_validate_json(_strip_fence(text))
    except ValidationError:
        return None


def _ask[T: BaseModel](
    provider: LLMProvider, request: ProviderRequest, model_type: type[T]
) -> tuple[T | None, list[ProviderReply]]:
    """Ask up to READ_ATTEMPTS times for an answer that parses. Provider errors propagate."""
    replies: list[ProviderReply] = []
    for _ in range(READ_ATTEMPTS):
        reply = provider.generate(request)
        replies.append(reply)
        parsed = _parse(reply.text, model_type)
        if parsed is not None:
            return parsed, replies
    return None, replies


def _tokens(replies: Sequence[ProviderReply], field: str) -> int | None:
    values = [getattr(reply, field) for reply in replies if getattr(reply, field) is not None]
    return sum(values) if values else None


def _second_opinion_reasons(
    provider: LLMProvider,
    event: SolutionEvent,
    result: AnalysisResult,
    replies: list[ProviderReply],
) -> list[str]:
    """Cross-check the complexities. A provider failure here must not throw the first answer away.

    The first answer cost a request that may be rationed, so a failed cross-check sends the post
    to review with the reason instead of failing the job and repeating the first call.
    """
    try:
        opinion, more = _ask(provider, build_opinion_request(event), ComplexityOpinion)
    except ProviderError as error:
        name = type(error).__name__
        return [f"the second opinion was unavailable ({name}), so the complexity was not checked"]
    replies += more
    if opinion is None:
        return ["the second opinion on complexity could not be read"]
    reasons: list[str] = []
    for label, first, second in (
        ("time", result.time_complexity, opinion.time_complexity),
        ("space", result.space_complexity, opinion.space_complexity),
    ):
        disagreement = compare_complexity(label, first, second)
        if disagreement:
            reasons.append(disagreement)
    return reasons


def analyse_solution(
    event: SolutionEvent, provider: LLMProvider, *, second_opinion: bool = True
) -> AnalysisOutcome:
    """Analyse one solution with a provider and decide whether the result can be trusted.

    A ProviderError from the first call is not caught, so the caller can retry or postpone. An
    answer that cannot be read, fails a rule, disagrees with the second opinion or could not be
    cross-checked is returned as needs_review with the reasons, never as ready.
    """
    code = event.submission.code
    parsed, replies = _ask(provider, build_analysis_request(event), AnalysisResult)
    if parsed is None:
        reasons: tuple[str, ...] = ("the model's answer could not be read as the expected JSON",)
        return _outcome(provider, replies, Verdict.NEEDS_REVIEW, None, reasons)
    review = review_analysis(parsed, code)
    reasons_list = list(review.reasons)
    if second_opinion:
        reasons_list += _second_opinion_reasons(provider, event, review.result, replies)
    if any(reply.fallback for reply in replies):
        reasons_list.append("the answer came from the fallback provider, so it needs a human look")
    verdict = Verdict.READY if not reasons_list else Verdict.NEEDS_REVIEW
    return _outcome(provider, replies, verdict, review.result, tuple(reasons_list))


def _outcome(
    provider: LLMProvider,
    replies: Sequence[ProviderReply],
    verdict: Verdict,
    result: AnalysisResult | None,
    reasons: tuple[str, ...],
) -> AnalysisOutcome:
    return AnalysisOutcome(
        verdict=verdict,
        result=result,
        reasons=reasons,
        provider=provider.name,
        model=replies[-1].model if replies else "",
        prompt_version=PROMPT_VERSION,
        input_tokens=_tokens(replies, "input_tokens"),
        output_tokens=_tokens(replies, "output_tokens"),
    )
