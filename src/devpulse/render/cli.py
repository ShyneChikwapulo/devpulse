import argparse
import os
import subprocess
import sys
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path

from devpulse.ingestion.leethub.builder import FileChange, events_from_changes
from devpulse.ingestion.leethub.local import DirectoryReader
from devpulse.ingestion.leethub.paths import parse_solution_path
from devpulse.render.html import render_cards
from devpulse.render.layout import CodeDoesNotFit
from devpulse.render.png import RasterError, get_rasterizer


def _head_commit(repo: Path) -> str:
    result = subprocess.run(
        ["git", "-C", str(repo), "rev-parse", "HEAD"],
        check=True,
        capture_output=True,
        text=True,
    )
    return result.stdout.strip()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Render the post card for one folder of a local LeetHub checkout."
    )
    parser.add_argument("repo", type=Path)
    parser.add_argument("folder")
    parser.add_argument("--out", type=Path, default=Path("out"))
    parser.add_argument(
        "--rasterizer",
        default=os.environ.get("DEVPULSE_RASTERIZER", "playwright"),
        help="playwright (default) or chrome; the default can be set with DEVPULSE_RASTERIZER",
    )
    args = parser.parse_args(argv)
    repo: Path = args.repo.expanduser()
    folder: str = args.folder
    out: Path = args.out
    try:
        rasterizer = get_rasterizer(args.rasterizer)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 2
    folder_path = repo / folder
    if not folder_path.is_dir():
        print(f"{folder_path} is not a folder", file=sys.stderr)
        return 2
    changes = [
        FileChange(f"{folder}/{entry.name}", "added")
        for entry in sorted(folder_path.iterdir())
        if parse_solution_path(f"{folder}/{entry.name}") is not None
    ]
    commit = _head_commit(repo)
    outcome = events_from_changes(
        changes,
        repository=f"local/{repo.name}",
        commit_sha=commit,
        occurred_at=datetime.now(UTC),
        source_event_id=f"local-{commit[:12]}",
        reader=DirectoryReader(repo),
    )
    status = 0
    for failure in outcome.failures:
        print(f"{failure.path}: {failure.reason}", file=sys.stderr)
        status = 1
    for event in outcome.events:
        stem = f"{event.problem.number:04d}-{event.problem.slug}-{event.submission.language}"
        try:
            cards = render_cards(event)
        except CodeDoesNotFit as error:
            print(f"{event.provenance.path}: {error}", file=sys.stderr)
            status = 1
            continue
        out.mkdir(parents=True, exist_ok=True)
        for number, html in enumerate(cards, start=1):
            name = stem if len(cards) == 1 else f"{stem}-{number}of{len(cards)}"
            (out / f"{name}.html").write_text(html, encoding="utf-8")
            try:
                rasterizer.rasterize(html, out / f"{name}.png")
            except (RasterError, FileNotFoundError) as error:
                print(f"{event.provenance.path}: {error}", file=sys.stderr)
                status = 1
                break
            print(out / f"{name}.png")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
