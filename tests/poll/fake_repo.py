import hashlib
import re
from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any

import httpx

from devpulse.poll.history import GitHubHistory

REPOSITORY = "ShyneChikwapulo/leetcode-solutions"
START = datetime(2026, 1, 1, tzinfo=UTC)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


class FakeRepo:
    """A small in-memory GitHub that answers the history calls DevPulse makes, for one branch."""

    def __init__(
        self,
        repository: str = REPOSITORY,
        branch: str = "main",
        *,
        newest_first: bool = False,
    ) -> None:
        self.repository = repository
        self.branch = branch
        self.newest_first = newest_first
        self.commits: list[dict[str, Any]] = []
        self.contents: dict[str, str] = {}
        self.requests: list[httpx.Request] = []
        self.fail_with: int | None = None
        self._salt = 0
        self.add([("README.md", "added")], START)

    def _make_sha(self, index: int) -> str:
        return hashlib.sha1(f"{self.repository}:{self._salt}:{index}".encode()).hexdigest()

    @property
    def head(self) -> str:
        return str(self.commits[-1]["sha"])

    def add(self, files: Sequence[tuple[str, ...]], when: datetime) -> str:
        sha = self._make_sha(len(self.commits))
        parent = self.commits[-1]["sha"] if self.commits else None
        self.commits.append({"sha": sha, "parent": parent, "date": when, "files": list(files)})
        return sha

    def rewrite(self) -> None:
        """Replace every commit with a new one, as a force push would."""
        self._salt += 1
        previous = self.commits
        self.commits = []
        for old in previous:
            self.add(old["files"], old["date"])

    def _summary(self, commit: dict[str, Any]) -> dict[str, Any]:
        parents = [{"sha": commit["parent"]}] if commit["parent"] else []
        stamp = _iso(commit["date"])
        return {
            "sha": commit["sha"],
            "parents": parents,
            "commit": {"committer": {"date": stamp}, "author": {"date": stamp}},
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.fail_with is not None:
            return httpx.Response(self.fail_with, json={"message": "down"})
        prefix = f"/repos/{self.repository}"
        path = request.url.path
        if not path.startswith(prefix):
            return httpx.Response(404, json={"message": "Not Found"})
        rest = path[len(prefix) :]
        params = request.url.params
        if rest == "":
            return httpx.Response(
                200, json={"full_name": self.repository, "default_branch": self.branch}
            )
        if rest == f"/branches/{self.branch}":
            return httpx.Response(200, json={"name": self.branch, "commit": {"sha": self.head}})
        found = re.fullmatch(r"/compare/([0-9a-f]{40})\.\.\.(.+)", rest)
        if found and found.group(2) == self.branch:
            return self._compare(found.group(1), params)
        if rest == "/commits":
            return self._list_commits(params)
        found = re.fullmatch(r"/commits/([0-9a-f]{40})", rest)
        if found:
            return self._commit(found.group(1), params)
        if rest.startswith("/contents/"):
            return self._contents(rest[len("/contents/") :])
        return httpx.Response(404, json={"message": "Not Found"})

    def _compare(self, base: str, params: httpx.QueryParams) -> httpx.Response:
        index = next((i for i, c in enumerate(self.commits) if c["sha"] == base), None)
        if index is None:
            return httpx.Response(404, json={"message": "Not Found"})
        newer = self.commits[index + 1 :]
        ordered = list(reversed(newer)) if self.newest_first else newer
        per_page = int(params.get("per_page", "30"))
        page = int(params.get("page", "1"))
        chunk = ordered[(page - 1) * per_page : page * per_page]
        body = {
            "status": "ahead" if newer else "identical",
            "total_commits": len(newer),
            "commits": [self._summary(commit) for commit in chunk],
        }
        return httpx.Response(200, json=body)

    def _commit(self, sha: str, params: httpx.QueryParams) -> httpx.Response:
        commit = next((c for c in self.commits if c["sha"] == sha), None)
        if commit is None:
            return httpx.Response(404, json={"message": "Not Found"})
        entries: list[dict[str, str]] = []
        for item in commit["files"]:
            entry = {"filename": item[0], "status": item[1]}
            if len(item) == 3:
                entry["previous_filename"] = item[2]
            entries.append(entry)
        per_page = int(params.get("per_page", "30"))
        page = int(params.get("page", "1"))
        chunk = entries[(page - 1) * per_page : page * per_page]
        return httpx.Response(200, json={**self._summary(commit), "files": chunk})

    def _list_commits(self, params: httpx.QueryParams) -> httpx.Response:
        wanted = params.get("path", "")
        for commit in reversed(self.commits):
            names = [item[0] for item in commit["files"]]
            if any(name == wanted or name.startswith(f"{wanted}/") for name in names):
                return httpx.Response(200, json=[self._summary(commit)])
        return httpx.Response(200, json=[])

    def _contents(self, path: str) -> httpx.Response:
        if path in self.contents:
            return httpx.Response(200, text=self.contents[path])
        prefix = f"{path}/"
        names = sorted(
            name
            for name in self.contents
            if name.startswith(prefix) and "/" not in name[len(prefix) :]
        )
        if not names:
            return httpx.Response(404, json={"message": "Not Found"})
        listing = [{"name": name[len(prefix) :], "path": name, "type": "file"} for name in names]
        return httpx.Response(200, json=listing)


def history_for(fake: FakeRepo, *, token: str | None = None) -> GitHubHistory:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return GitHubHistory(fake.repository, token=token, client=client)
