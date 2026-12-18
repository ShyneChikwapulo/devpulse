import base64
import hashlib
import re
import secrets
import time
from collections.abc import Callable, Sequence
from typing import Any

import httpx

from devpulse.publish.errors import (
    PublishError,
    PublishRateLimited,
    PublishRejected,
    PublishUnavailable,
)
from devpulse.publish.model import PlannedCommit, PullRequest
from devpulse.publish.tokens import StaticToken, TokenSource

DEFAULT_API_URL = "https://api.github.com"
API_VERSION = "2022-11-28"
MAX_MESSAGE_CHARS = 300
MAX_READ_CHARS = 2000
FILE_MODE = "100644"
_REPOSITORY = re.compile(r"^[\w.-]+/[\w.-]+$")


def git_blob_sha(content: bytes) -> str:
    """The hash git gives a file, which GitHub reports for every file in a repository."""
    header = b"blob %d\0" % len(content)
    return hashlib.sha1(header + content, usedforsecurity=False).hexdigest()


def _json(response: httpx.Response) -> Any:
    try:
        return response.json()
    except ValueError as error:
        raise PublishUnavailable("GitHub returned a response that is not JSON") from error


def _field(data: Any, *path: str) -> Any:
    value = data
    for key in path:
        if not isinstance(value, dict) or key not in value:
            where = ".".join(path)
            raise PublishUnavailable(f"GitHub returned an unexpected response (no {where})")
        value = value[key]
    return value


def _text(data: Any, *path: str) -> str:
    value = _field(data, *path)
    if not isinstance(value, str) or not value:
        raise PublishUnavailable(f"GitHub returned an unexpected {'.'.join(path)}")
    return value


def _pull_request(data: Any) -> PullRequest:
    number = _field(data, "number")
    if not isinstance(number, int) or isinstance(number, bool):
        raise PublishUnavailable("GitHub returned an unexpected pull request number")
    merged = bool(data.get("merged")) or data.get("merged_at") is not None
    return PullRequest(
        number=number, url=_text(data, "html_url"), state=_text(data, "state"), merged=merged
    )


class PortfolioRepository:
    """Writes to the portfolio repository through GitHub's REST API, with a fine-grained token.

    One post is one commit, built from blobs and trees on top of the base branch, so a post's
    markdown and images arrive together or not at all. The branch name decides identity: asking
    again for the same branch returns the pull request that exists instead of making another.
    The token travels in a header only and is removed from every error message.
    """

    def __init__(
        self,
        repository: str,
        token: str | TokenSource,
        *,
        client: httpx.Client | None = None,
        api_url: str = DEFAULT_API_URL,
        timeout_seconds: float = 30.0,
        clock: Callable[[], float] = time.time,
    ) -> None:
        if _REPOSITORY.match(repository) is None:
            raise ValueError("the repository must look like owner/name")
        if isinstance(token, str):
            if not token:
                raise ValueError("a GitHub token is required")
            source: TokenSource = StaticToken(token)
        else:
            source = token
        self._owner, self._name = repository.split("/")
        self._source = source
        self._api_url = api_url.rstrip("/")
        self._client = client or httpx.Client(timeout=timeout_seconds)
        self._clock = clock

    @property
    def repository(self) -> str:
        return f"{self._owner}/{self._name}"

    @property
    def credentials(self) -> str:
        return self._source.description()

    def _path(self, suffix: str) -> str:
        return f"/repos/{self._owner}/{self._name}{suffix}"

    def _request(
        self,
        method: str,
        path: str,
        *,
        json: Any = None,
        params: dict[str, str] | None = None,
    ) -> httpx.Response:
        headers = {
            "Authorization": f"Bearer {self._source.token()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
        }
        try:
            return self._client.request(
                method, f"{self._api_url}{path}", headers=headers, json=json, params=params
            )
        except httpx.TransportError as error:
            raise PublishUnavailable(f"could not reach GitHub: {type(error).__name__}") from error

    def _send(
        self, method: str, path: str, *, json: Any = None, params: dict[str, str] | None = None
    ) -> httpx.Response:
        response = self._request(method, path, json=json, params=params)
        if response.status_code >= 400:
            raise self._error_for(response)
        return response

    def _find(self, path: str) -> httpx.Response | None:
        response = self._request("GET", path)
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise self._error_for(response)
        return response

    def _message(self, response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return response.text[:MAX_READ_CHARS]
        message = body.get("message") if isinstance(body, dict) else None
        if isinstance(message, str) and message:
            return message[:MAX_READ_CHARS]
        return response.text[:MAX_READ_CHARS]

    def _retry_after(self, response: httpx.Response) -> float | None:
        value = response.headers.get("retry-after", "").strip()
        if value.isdigit():
            return float(value)
        reset = response.headers.get("x-ratelimit-reset", "").strip()
        if reset.isdigit():
            return max(float(reset) - self._clock(), 1.0)
        return None

    def _error_for(self, response: httpx.Response) -> PublishError:
        status = response.status_code
        detail = self._message(response)
        for secret in self._source.secrets():
            detail = detail.replace(secret, "[token]")
        detail = detail[:MAX_MESSAGE_CHARS]
        needs = response.headers.get("x-accepted-github-permissions", "").strip()
        hint = f" (this endpoint needs: {needs})" if needs else ""
        text = f"GitHub returned {status}: {detail}{hint}"
        for secret in self._source.secrets():
            text = text.replace(secret, "[token]")
        limited = response.headers.get("x-ratelimit-remaining") == "0" or (
            "rate limit" in detail.lower()
        )
        if status == 429 or (status == 403 and limited):
            return PublishRateLimited(text, self._retry_after(response))
        if status == 401:
            return PublishRejected(f"{text}. The token may be wrong, expired or revoked")
        if status == 404:
            return PublishRejected(
                f"{text}. The repository, branch or object does not exist, "
                "or the token cannot see it"
            )
        if status == 408 or status >= 500:
            return PublishUnavailable(text)
        return PublishRejected(text)

    def branch_head(self, branch: str) -> str | None:
        """The commit a branch points to, or None when the branch is not there."""
        response = self._find(self._path(f"/git/ref/heads/{branch}"))
        return None if response is None else _text(_json(response), "object", "sha")

    def _required_head(self, branch: str) -> str:
        head = self.branch_head(branch)
        if head is None:
            raise PublishRejected(
                f"the branch {branch} was not found in {self.repository}, "
                "or the token cannot see it"
            )
        return head

    def find_pull_request(self, branch: str) -> PullRequest | None:
        """The pull request opened from this branch, open or closed, if there is one."""
        response = self._send(
            "GET",
            self._path("/pulls"),
            params={"head": f"{self._owner}:{branch}", "state": "all", "per_page": "5"},
        )
        found = _json(response)
        if not isinstance(found, list):
            raise PublishUnavailable("GitHub returned an unexpected list of pull requests")
        return _pull_request(found[0]) if found else None

    def file_sha(self, path: str, ref: str) -> str | None:
        """The git hash of a file on a branch, or None when the file is not there."""
        response = self._request("GET", self._path(f"/contents/{path}"), params={"ref": ref})
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            raise self._error_for(response)
        data = _json(response)
        if not isinstance(data, dict) or data.get("type") != "file":
            raise PublishUnavailable("GitHub returned an unexpected answer for a file")
        return _text(data, "sha")

    def get_pull_request(self, number: int) -> PullRequest:
        return _pull_request(_json(self._send("GET", self._path(f"/pulls/{number}"))))

    def _create_blob(self, content: bytes) -> str:
        body = {"content": base64.b64encode(content).decode("ascii"), "encoding": "base64"}
        return _text(_json(self._send("POST", self._path("/git/blobs"), json=body)), "sha")

    def _create_tree(self, base_tree: str, entries: list[dict[str, str]]) -> str:
        body = {"base_tree": base_tree, "tree": entries}
        return _text(_json(self._send("POST", self._path("/git/trees"), json=body)), "sha")

    def _create_commit(self, message: str, tree: str, parent: str) -> str:
        body = {"message": message, "tree": tree, "parents": [parent]}
        return _text(_json(self._send("POST", self._path("/git/commits"), json=body)), "sha")

    def _push_commits(self, branch: str, base: str, commits: Sequence[PlannedCommit]) -> None:
        head = self._required_head(base)
        tree = _text(_json(self._send("GET", self._path(f"/git/commits/{head}"))), "tree", "sha")
        for commit in commits:
            entries = [
                {
                    "path": file.path,
                    "mode": FILE_MODE,
                    "type": "blob",
                    "sha": self._create_blob(file.content),
                }
                for file in commit.files
            ]
            tree = self._create_tree(tree, entries)
            head = self._create_commit(commit.message, tree, head)
        try:
            self._send(
                "POST", self._path("/git/refs"), json={"ref": f"refs/heads/{branch}", "sha": head}
            )
        except PublishRejected as error:
            if "already exists" not in str(error).lower():
                raise

    def open_pull_request(
        self,
        *,
        branch: str,
        base: str,
        commits: Sequence[PlannedCommit],
        title: str,
        body: str,
    ) -> PullRequest:
        """Put the commits on a new branch and open a pull request, once.

        A pull request that already exists for the branch is returned as it is. A branch that
        exists without a pull request, because an earlier try stopped half way, only gets its
        pull request. The branch name must therefore be derived from the content.
        """
        if not commits:
            raise ValueError("a pull request needs at least one commit")
        existing = self.find_pull_request(branch)
        if existing is not None:
            return existing
        if self.branch_head(branch) is None:
            self._push_commits(branch, base, commits)
        payload = {"title": title, "head": branch, "base": base, "body": body}
        return _pull_request(_json(self._send("POST", self._path("/pulls"), json=payload)))

    def check_access(self, base: str, *, write: bool = False) -> tuple[str, ...]:
        """Show what the token can do. With write, a throw-away branch is made and deleted.

        Opening a pull request cannot be tested without making one, so that permission is
        proved by the first real pull request.
        """
        info = _json(self._send("GET", self._path("")))
        visibility = "private" if info.get("private") else "public"
        lines = [
            f"repository {_text(info, 'full_name')} is reachable ({visibility}), "
            f"default branch {_text(info, 'default_branch')}"
        ]
        head = self._required_head(base)
        lines.append(f"branch {base} is at {head[:10]}")
        self._send("GET", self._path("/pulls"), params={"state": "all", "per_page": "1"})
        lines.append("pull requests can be read")
        if not write:
            lines.append("writing was not tested; run again with --write")
            return tuple(lines)
        name = f"devpulse/access-check-{secrets.token_hex(4)}"
        self._send("POST", self._path("/git/refs"), json={"ref": f"refs/heads/{name}", "sha": head})
        self._send("DELETE", self._path(f"/git/refs/heads/{name}"))
        lines.append("a branch could be created and deleted, so contents can be written")
        return tuple(lines)
