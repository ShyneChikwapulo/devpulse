import argparse
import sys
import textwrap
from collections.abc import Sequence
from pathlib import Path

from pydantic import ValidationError
from sqlalchemy.orm import Session, sessionmaker

from devpulse.analysis.prompt import numbered_listing
from devpulse.analysis.schema import AnalysisResult, ComplexityClaim
from devpulse.db.engine import create_db_engine, session_factory
from devpulse.jobs.settings import WorkerSettings
from devpulse.review import service
from devpulse.review.service import PostDetail, PostSummary, ReviewError

WIDTH = 88


def _wrap(text: str, indent: str = "  ") -> str:
    return textwrap.fill(text, width=WIDTH, initial_indent=indent, subsequent_indent=indent)


def _list_text(summaries: list[PostSummary]) -> str:
    if not summaries:
        return "no posts"
    lines = [f"{'id':>4}  {'status':<13}{'post':<28}{'rev':>3}  problem"]
    for item in summaries:
        cost = f"{item.time_complexity or '-'} time, {item.space_complexity or '-'} space"
        lines.append(
            f"{item.id:>4}  {item.status:<13}{item.problem_key:<28}{item.revision:>3}"
            f"  {item.title} ({cost})"
        )
    return "\n".join(lines)


def _claim_lines(label: str, claim: ComplexityClaim, code_lines: list[str]) -> list[str]:
    cited = ", ".join(str(number) for number in claim.evidence_lines) or "none"
    lines = [f"{label} {claim.big_o}  (cites lines: {cited})", _wrap(claim.explanation)]
    for number in sorted(set(claim.evidence_lines)):
        if 1 <= number <= len(code_lines):
            lines.append(f"      {number:>3} | {code_lines[number - 1]}")
    return lines


def _detail_text(detail: PostDetail) -> str:
    problem = detail.event.problem
    level = f" ({problem.difficulty.value})" if problem.difficulty else ""
    topics = ", ".join(problem.topics) or "none"
    code = detail.event.submission.code
    code_lines = code.split("\n")
    out = [
        f"Post {detail.id}  {detail.problem_key}  [{detail.status}]  revision {detail.revision}",
        f"{problem.number}. {problem.title}{level}  topics: {topics}",
    ]
    analysis = detail.analysis
    if analysis is None:
        out.append("No analysis yet.")
    else:
        out.append(
            f"Analysis {analysis.id}: {analysis.outcome} by {analysis.provider} / "
            f"{analysis.model} (prompt {analysis.prompt_version})"
        )
        if analysis.reasons:
            out.append("Reasons:")
            out += [_wrap(f"- {reason}") for reason in analysis.reasons]
        else:
            out.append("Reasons: none")
        result = analysis.result
        if result is not None:
            out += [
                f"Approach: {result.approach_name}",
                _wrap(result.approach),
                *_claim_lines("Time ", result.time_complexity, code_lines),
                *_claim_lines("Space", result.space_complexity, code_lines),
                f"Techniques: {', '.join(result.techniques) or 'none'}",
                f"Caption ({len(result.caption)} characters):",
                _wrap(result.caption),
                f"Confidence: {result.confidence}",
            ]
            out += [_wrap(f"Concern: {concern}") for concern in result.concerns]
    out += ["", "Code:", numbered_listing(code)]
    return "\n".join(out)


def _load_result(path: str) -> AnalysisResult:
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError as error:
        raise ReviewError(f"cannot read {path}: {error.strerror}") from error
    try:
        return AnalysisResult.model_validate_json(text)
    except ValidationError as error:
        first = error.errors()[0]["msg"]
        raise ReviewError(
            f"{path} is not a valid analysis: {error.error_count()} problem(s), first: {first}"
        ) from error


def _edit(sessions: sessionmaker[Session], owner_id: str, args: argparse.Namespace) -> int:
    if args.from_file is None and args.caption is None:
        raise ReviewError("give --caption, --from-file or both")
    with sessions() as session:
        detail = service.get_post(session, owner_id, args.post_id)
    if args.from_file is not None:
        base: AnalysisResult | None = _load_result(args.from_file)
    else:
        base = detail.analysis.result if detail.analysis else None
    if base is None:
        raise ReviewError("the post has no analysis to edit; give a complete one with --from-file")
    if args.caption is not None:
        base = base.model_copy(update={"caption": args.caption})
    with sessions.begin() as session:
        warnings = service.edit(session, owner_id, args.post_id, base)
    print(f"post {args.post_id} edited and ready for approval")
    for warning in warnings:
        print(f"warning: {warning}")
    return 0


def _run(sessions: sessionmaker[Session], owner_id: str, args: argparse.Namespace) -> int:
    if args.command == "list":
        with sessions() as session:
            print(_list_text(service.list_posts(session, owner_id, status=args.status)))
    elif args.command == "show":
        with sessions() as session:
            detail = service.get_post(session, owner_id, args.post_id)
        if args.as_json:
            if detail.analysis is None or detail.analysis.result is None:
                raise ReviewError(f"post {args.post_id} has no analysis result to show")
            print(detail.analysis.result.model_dump_json(indent=2))
        else:
            print(_detail_text(detail))
    elif args.command == "approve":
        with sessions.begin() as session:
            service.approve(session, owner_id, args.post_id, accept_reasons=args.accept_reasons)
        print(f"post {args.post_id} approved")
    elif args.command == "skip":
        with sessions.begin() as session:
            service.skip(session, owner_id, args.post_id)
        print(f"post {args.post_id} skipped")
    elif args.command == "reopen":
        with sessions.begin() as session:
            target = service.reopen(session, owner_id, args.post_id)
        print(f"post {args.post_id} reopened as {target.value}")
    else:
        return _edit(sessions, owner_id, args)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="devpulse.review", description="Review DevPulse posts.")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="list posts")
    listing.add_argument("--status", help="only posts in this status")
    show = commands.add_parser("show", help="show a post and its analysis")
    show.add_argument("post_id", type=int)
    show.add_argument("--json", dest="as_json", action="store_true", help="print the result only")
    approve = commands.add_parser("approve", help="approve a post for publishing")
    approve.add_argument("post_id", type=int)
    approve.add_argument("--accept-reasons", action="store_true")
    for name, text in (
        ("skip", "do not publish this post"),
        ("reopen", "bring a skipped post back"),
    ):
        commands.add_parser(name, help=text).add_argument("post_id", type=int)
    edit = commands.add_parser("edit", help="store your own version of the analysis")
    edit.add_argument("post_id", type=int)
    edit.add_argument("--caption", help="a new caption")
    edit.add_argument("--from-file", help="a complete analysis as JSON, see show --json")
    args = parser.parse_args(argv)
    try:
        settings = WorkerSettings()
    except ValidationError as error:
        print(f"configuration error: {error}", file=sys.stderr)
        return 2
    sessions = session_factory(create_db_engine(settings.database_url.get_secret_value()))
    try:
        return _run(sessions, settings.owner_id, args)
    except ReviewError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
