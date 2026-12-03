from collections.abc import Sequence
from typing import Any

REPOSITORY = "ShyneChikwapulo/leetcode-solutions"
SHA_README = "498cd49a8eeb067da22864d738592f740d938f9d"
SHA_SOLUTION = "34968dba224364485ce7df9175cb24506aa86515"
SHA_TOPICS = "f99e8927f02f90d546586429eb440bf33a98dde7"
SHA_RESUBMISSION = "8eba11d572921cc20f08c3b0d195382657e31b10"
SOLUTION = "0009-palindrome-number/0009-palindrome-number.cs"
PROBLEM_README = "0009-palindrome-number/README.md"
ROOT_README = "README.md"


def commit(
    sha: str,
    timestamp: str,
    *,
    added: Sequence[str] = (),
    modified: Sequence[str] = (),
    removed: Sequence[str] = (),
) -> dict[str, Any]:
    return {
        "id": sha,
        "timestamp": timestamp,
        "added": list(added),
        "modified": list(modified),
        "removed": list(removed),
    }


def push(
    commits: Sequence[dict[str, Any]],
    *,
    before: str = "0" * 40,
    ref: str = "refs/heads/main",
    default_branch: str = "main",
    deleted: bool = False,
) -> dict[str, Any]:
    """Build a push event with the fields DevPulse reads, in GitHub's documented shape."""
    head = commits[-1] if commits else None
    return {
        "ref": ref,
        "before": before,
        "after": head["id"] if head else before,
        "deleted": deleted,
        "repository": {
            "full_name": REPOSITORY,
            "default_branch": default_branch,
            "private": False,
        },
        "commits": list(commits),
        "head_commit": head,
        "pusher": {"name": "ShyneChikwapulo"},
    }
