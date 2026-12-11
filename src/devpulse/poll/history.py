import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal
from urllib.parse import quote

import httpx

from devpulse.ingestion.github.contents import GitHubError, describe_failure

API_URL = "https://api.github.com"
PAGE_SIZE = 100
MAX_PAGES = 10
MAX_FILE_PAGES = 30
_REPOSITORY = re.compile(r"^[\w.-]+/[\w.-]+$")
_SHA = re.compile(r"^[0-9a-f]{40}$")

Status = Literal["added", "modified", "removed"]


class CursorLost(Exception):
    """The commit that was read last is no longer in the branch, for example after a force push."""


@dataclass(frozen=True)
class CommitInfo:
    sha: str
    timestamp: datetime


@dataclass(frozen=True)
class ChangedFile:
    path: str
    status: Status


@dataclass(frozen=True)
class Comparison:
    status: str
    commits: tuple[CommitInfo, ...]


def _sha(data: Any) -> str:
    value = data.get("sha") if isinstance(data, dict) else None
    if not isinstance(value, str) or _SHA.match(value) is None:
        raise GitHubError("GitHub returned an unexpected commit id")
    return value


def _timestamp(data: Any) -> datetime:
    commit = data.get("commit") if isinstance(data, dict) else None
    for who in ("committer", "author"):
        person = commit.get(who) if isinstance(commit, dict) else None
        date = person.get("date") if isinstance(person, dict) else None
        if not isinstance(date, str):
            continue
        try:
            parsed = datetime.fromisoformat(date)
        except ValueError:
            continue
        if parsed.tzinfo is not None:
            return parsed
    raise GitHubError("a commit from GitHub has no readable date")


def _changes_of(entry: Any) -> list[ChangedFile]:
    if not isinstance(entry, dict):
        return []
    name = entry.get("filename")
    state = entry.get("status")
    if not isinstance(name, str) or not name:
        return []
    if state in ("added", "copied"):
        return [ChangedFile(name, "added")]
    if state in ("modified", "changed"):
        return [ChangedFile(name, "modified")]
    if state == "removed":
        return [ChangedFile(name, "removed")]
    if state == "renamed":
        previous = entry.get("previous_filename")
        moved = [ChangedFile(previous, "removed")] if isinstance(previous, str) and previous else []
        return [*moved, ChangedFile(name, "added")]
    return []


def _chronological(base: str, items: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Order commits oldest first by following parent links from the base commit.

    This does not rely on the order GitHub happens to return them in. When the commits do not
    form one unbroken line, the order they arrived in is kept.
    """
    by_parent: dict[str, dict[str, Any]] = {}
    for item in items.values():
        parents = item.get("parents")
        if isinstance(parents, list) and len(parents) == 1 and isinstance(parents[0], dict):
            by_parent[str(parents[0].get("sha"))] = item
    ordered: list[dict[str, Any]] = []
    current = base
    while current in by_parent and len(ordered) <= len(items):
        item = by_parent[current]
        ordered.append(item)
        current = _sha(item)
    return ordered if len(ordered) == len(items) else list(items.values())


class GitHubHistory:
    """Reads the history of one repository through GitHub's API: new commits and their files.

    Anything that goes wrong with GitHub raises GitHubError, which is worth trying again later.
    A token is optional for a public repository and raises the rate limit. Error messages never
    contain the token.
    """

    def __init__(
        self,
        repository: str,
        *,
        token: str | None = None,
        client: httpx.Client | None = None,
        api_url: str = API_URL,
        timeout_seconds: float = 15.0,
    ) -> None:
        if _REPOSITORY.match(repository) is None:
            raise ValueError(f"{repository!r} is not an owner/name repository")
        self._repository = repository
        self._api_url = api_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "devpulse",
        }
        if token:
            self._headers["Authorization"] = f"Bearer {token}"

    def _get(
        self, path: str, params: dict[str, str] | None = None, *, missing_ok: bool = False
    ) -> Any:
        url = f"{self._api_url}/repos/{self._repository}{path}"
        try:
            response = self._client.get(url, params=params, headers=self._headers)
        except httpx.HTTPError as error:
            raise GitHubError(f"could not reach GitHub: {type(error).__name__}") from error
        if response.status_code == 404 and missing_ok:
            return None
        if response.status_code != 200:
            raise GitHubError(
                describe_failure(
                    response, path or "/", authenticated="Authorization" in self._headers
                )
            )
        try:
            return response.json()
        except ValueError as error:
            raise GitHubError("GitHub returned a response that is not JSON") from error

    def default_branch(self) -> str:
        data = self._get("")
        name = data.get("default_branch") if isinstance(data, dict) else None
        if not isinstance(name, str) or not name:
            raise GitHubError("GitHub did not name the default branch")
        return name

    def head_sha(self, branch: str) -> str:
        data = self._get(f"/branches/{quote(branch, safe='/')}")
        return _sha(data.get("commit") if isinstance(data, dict) else None)

    def compare(self, base: str, branch: str) -> Comparison:
        """The commits on the branch after base, oldest first.

        Raises CursorLost when base is not part of the branch's history. A comparison whose
        status is not ahead, such as behind or diverged, carries no commits.
        """
        spec = f"/compare/{base}...{quote(branch, safe='/')}"
        collected: dict[str, dict[str, Any]] = {}
        total = 0
        for page in range(1, MAX_PAGES + 1):
            params = {"per_page": str(PAGE_SIZE), "page": str(page)}
            data = self._get(spec, params, missing_ok=True)
            if data is None:
                raise CursorLost(f"the commit {base[:10]} is not in the history of {branch}")
            count = data.get("total_commits") if isinstance(data, dict) else None
            items = data.get("commits") if isinstance(data, dict) else None
            if not isinstance(count, int) or isinstance(count, bool) or not isinstance(items, list):
                raise GitHubError("GitHub returned an unexpected comparison")
            status = str(data.get("status", ""))
            if status != "ahead":
                return Comparison(status, ())
            total = count
            for item in items:
                if isinstance(item, dict):
                    collected[_sha(item)] = item
            if len(collected) >= total or not items:
                break
        if len(collected) < total:
            raise CursorLost(f"there are more than {len(collected)} new commits on {branch}")
        ordered = _chronological(base, collected)
        commits = tuple(CommitInfo(_sha(item), _timestamp(item)) for item in ordered)
        return Comparison("ahead", commits)

    def commit_changes(self, sha: str) -> tuple[ChangedFile, ...]:
        """The files one commit changed. A rename is a removal plus an addition."""
        changes: list[ChangedFile] = []
        for page in range(1, MAX_FILE_PAGES + 1):
            params = {"per_page": str(PAGE_SIZE), "page": str(page)}
            data = self._get(f"/commits/{sha}", params)
            files = data.get("files") if isinstance(data, dict) else None
            if not isinstance(files, list):
                raise GitHubError(f"GitHub returned no file list for the commit {sha[:10]}")
            for entry in files:
                changes += _changes_of(entry)
            if len(files) < PAGE_SIZE:
                break
        return tuple(changes)

    def list_folder(self, folder: str, ref: str) -> tuple[str, ...]:
        """The paths of the files directly inside a folder at a commit, or none if it is missing."""
        path = f"/contents/{quote(folder.strip('/'), safe='/')}"
        data = self._get(path, {"ref": ref}, missing_ok=True)
        if data is None:
            return ()
        if not isinstance(data, list):
            raise GitHubError(f"{folder} is not a folder")
        paths = [
            item["path"]
            for item in data
            if isinstance(item, dict)
            and item.get("type") == "file"
            and isinstance(item.get("path"), str)
        ]
        return tuple(sorted(paths))

    def last_commit_of(self, path: str, branch: str) -> CommitInfo | None:
        """The newest commit on the branch that touched a path, if there is one."""
        data = self._get("/commits", {"path": path, "sha": branch, "per_page": "1"})
        if not isinstance(data, list) or not data:
            return None
        return CommitInfo(_sha(data[0]), _timestamp(data[0]))
