import hashlib
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from zoneinfo import ZoneInfo

from sqlalchemy.orm import Session, sessionmaker

from devpulse.db.models import PublicationStatus
from devpulse.publish.bundle import build_bundle
from devpulse.publish.errors import PostNotPublishable
from devpulse.publish.github import PortfolioRepository, git_blob_sha
from devpulse.publish.model import PlannedCommit, PullRequest
from devpulse.publish.post_file import plan_paths
from devpulse.publish.store import list_publications
from devpulse.render.png import Rasterizer

Sessions = sessionmaker[Session]


@dataclass(frozen=True)
class RefreshPlan:
    """The cards that differ from the portfolio. Titles are for the pull request, never the log."""

    commits: tuple[PlannedCommit, ...]
    posts: tuple[tuple[int, str], ...]
    changed: int
    unchanged: int
    notes: tuple[str, ...]


@dataclass(frozen=True)
class RefreshReport:
    lines: tuple[str, ...]
    pull_request: PullRequest | None


def branch_for(commits: Sequence[PlannedCommit]) -> str:
    """A branch name made from the content, so asking again returns the same pull request."""
    digest = hashlib.sha1(usedforsecurity=False)
    for commit in commits:
        for file in commit.files:
            digest.update(f"{file.path}\0{git_blob_sha(file.content)}\0".encode())
    return f"devpulse/refresh-cards-{digest.hexdigest()[:10]}"


def plan_refresh(
    sessions: Sessions,
    repository: PortfolioRepository,
    rasterizer: Rasterizer,
    *,
    owner_id: str,
    base_branch: str,
    zone: ZoneInfo,
    post_ids: Collection[int] | None = None,
) -> RefreshPlan:
    """Redraw the cards of every published post and keep the ones that differ from the portfolio.

    The cards come from the event and analysis stored with the merged publication. A post is left
    out when the current design needs a different number of cards than the portfolio holds,
    because its markdown refers to a fixed number of images.
    """
    with sessions() as session:
        records = list_publications(session, owner_id, [PublicationStatus.MERGED.value])
    commits: list[PlannedCommit] = []
    posts: list[tuple[int, str]] = []
    notes: list[str] = []
    changed = 0
    unchanged = 0
    seen: set[int] = set()
    if not records:
        notes.append("no published posts to refresh")
    for record in reversed(records):
        opened = record.opened_at.astimezone(zone)
        for post in record.posts:
            if post.post_id in seen or (post_ids is not None and post.post_id not in post_ids):
                continue
            seen.add(post.post_id)
            label = f"post {post.post_id}"
            try:
                bundle = build_bundle(post.event, post.result, opened, rasterizer)
            except PostNotPublishable as error:
                notes.append(f"{label} left out: {error}")
                continue
            images = bundle.files[1:]
            existing = [repository.file_sha(file.path, base_branch) for file in images]
            if any(sha is None for sha in existing):
                notes.append(
                    f"{label} left out: its cards are not all in the portfolio, "
                    "or the current design needs more of them"
                )
                continue
            beyond = plan_paths(post.event, opened, len(images) + 1).images[-1]
            if repository.file_sha(beyond, base_branch) is not None:
                notes.append(
                    f"{label} left out: the portfolio holds more cards "
                    "than the current design makes"
                )
                continue
            different = tuple(
                file
                for file, sha in zip(images, existing, strict=True)
                if git_blob_sha(file.content) != sha
            )
            unchanged += len(images) - len(different)
            if not different:
                continue
            changed += len(different)
            problem = post.event.problem
            posts.append((post.post_id, problem.title))
            message = f"tune(feed): redraw the cards of LeetCode {problem.number} {problem.title}"
            commits.append(PlannedCommit(message, different))
    return RefreshPlan(tuple(commits), tuple(posts), changed, unchanged, tuple(notes))


def run_refresh(
    sessions: Sessions,
    repository: PortfolioRepository,
    rasterizer: Rasterizer,
    *,
    owner_id: str,
    base_branch: str,
    zone: ZoneInfo,
    post_ids: Collection[int] | None = None,
    dry_run: bool = False,
) -> RefreshReport:
    """Open one pull request that replaces the cards that differ. Writes nothing when dry."""
    plan = plan_refresh(
        sessions,
        repository,
        rasterizer,
        owner_id=owner_id,
        base_branch=base_branch,
        zone=zone,
        post_ids=post_ids,
    )
    lines = list(plan.notes)
    lines.append(
        f"{plan.changed} card(s) of {len(plan.posts)} post(s) differ from the portfolio, "
        f"{plan.unchanged} already match"
    )
    if not plan.commits:
        return RefreshReport(tuple(lines), None)
    if dry_run:
        lines += [f"would redraw post {post_id}" for post_id, _ in plan.posts]
        lines.append("dry run: nothing was opened")
        return RefreshReport(tuple(lines), None)
    branch = branch_for(plan.commits)
    existing = repository.find_pull_request(branch)
    if existing is not None:
        lines.append(
            f"pull request #{existing.number} already exists for these cards and is "
            f"{existing.state}: {existing.url}"
        )
        if existing.state == "closed":
            lines.append(
                "it was closed, so these cards are not proposed again. Reopen it on GitHub, "
                "or change the design first"
            )
        return RefreshReport(tuple(lines), existing)
    body = (
        "DevPulse redrew the cards of published posts with the current design.\n\n"
        + "\n".join(f"- post {post_id}: {title}" for post_id, title in plan.posts)
        + "\n\nOnly the card images change. The text of the posts is untouched."
    )
    pull = repository.open_pull_request(
        branch=branch,
        base=base_branch,
        commits=plan.commits,
        title=f"Refresh the cards of {len(plan.posts)} published post(s)",
        body=body,
    )
    lines.append(
        f"opened pull request #{pull.number} with {plan.changed} card(s) of "
        f"{len(plan.posts)} post(s): {pull.url}"
    )
    lines.append("Look at the deploy preview, then merge it on GitHub. Nothing needs recording.")
    return RefreshReport(tuple(lines), pull)
