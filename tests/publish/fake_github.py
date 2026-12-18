import base64
import hashlib
import json
import re
from typing import Any

import httpx

OWNER = "owner"
NAME = "portfolio"
TOKEN = "ghp_not_a_real_token_value"
BASE = "main"


def _sha(*parts: bytes) -> str:
    digest = hashlib.sha1()
    for part in parts:
        digest.update(part + b"\0")
    return digest.hexdigest()


def _missing() -> httpx.Response:
    return httpx.Response(404, json={"message": "Not Found"})


class FakeGitHub:
    """A small in-memory GitHub that answers the Git Data and pull request calls we make."""

    def __init__(self, base_files: dict[str, bytes] | None = None) -> None:
        self.blobs: dict[str, bytes] = {}
        self.trees: dict[str, dict[str, str]] = {}
        self.commits: dict[str, dict[str, Any]] = {}
        self.refs: dict[str, str] = {}
        self.pulls: list[dict[str, Any]] = []
        self.requests: list[tuple[str, str]] = []
        entries = {path: self._store_blob(data) for path, data in (base_files or {}).items()}
        tree = self._store_tree(entries)
        root = _sha(b"commit", tree.encode(), b"root")
        self.commits[root] = {"tree": tree, "parents": [], "message": "root"}
        self.refs[BASE] = root

    def _store_blob(self, content: bytes) -> str:
        sha = _sha(b"blob", content)
        self.blobs[sha] = content
        return sha

    def _store_tree(self, entries: dict[str, str]) -> str:
        sha = _sha(b"tree", json.dumps(entries, sort_keys=True).encode())
        self.trees[sha] = dict(entries)
        return sha

    def branch_files(self, branch: str) -> dict[str, bytes]:
        tree = self.trees[self.commits[self.refs[branch]]["tree"]]
        return {path: self.blobs[sha] for path, sha in tree.items()}

    def branch_messages(self, branch: str) -> list[str]:
        messages: list[str] = []
        sha: str | None = self.refs[branch]
        while sha is not None:
            commit = self.commits[sha]
            messages.append(commit["message"])
            sha = commit["parents"][0] if commit["parents"] else None
        return messages

    def count(self, method: str, fragment: str = "") -> int:
        return len([1 for m, path in self.requests if m == method and fragment in path])

    def merge(self, number: int) -> None:
        pull = self.pulls[number - 1]
        pull["state"] = "closed"
        pull["merged_at"] = "2026-12-09T12:00:00Z"

    def close(self, number: int) -> None:
        self.pulls[number - 1]["state"] = "closed"

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, request.url.path))
        if request.headers.get("authorization") != f"Bearer {TOKEN}":
            return httpx.Response(401, json={"message": "Bad credentials"})
        prefix = f"/repos/{OWNER}/{NAME}"
        if not request.url.path.startswith(prefix):
            return _missing()
        body: dict[str, Any] = json.loads(request.content) if request.content else {}
        return self._route(request.method, request.url.path[len(prefix) :], body, request)

    def _route(
        self, method: str, rest: str, body: dict[str, Any], request: httpx.Request
    ) -> httpx.Response:
        if method == "GET" and rest == "":
            info = {"name": NAME, "full_name": f"{OWNER}/{NAME}", "default_branch": BASE}
            return httpx.Response(200, json={**info, "private": True})
        if method == "GET" and (found := re.fullmatch(r"/git/ref/heads/(.+)", rest)):
            sha = self.refs.get(found.group(1))
            if sha is None:
                return _missing()
            return httpx.Response(
                200, json={"ref": f"refs/heads/{found.group(1)}", "object": {"sha": sha}}
            )
        if method == "GET" and (found := re.fullmatch(r"/git/commits/([0-9a-f]+)", rest)):
            commit = self.commits.get(found.group(1))
            if commit is None:
                return _missing()
            return httpx.Response(
                200,
                json={
                    "sha": found.group(1),
                    "message": commit["message"],
                    "tree": {"sha": commit["tree"]},
                    "parents": [{"sha": parent} for parent in commit["parents"]],
                },
            )
        if method == "POST" and rest == "/git/blobs":
            assert body["encoding"] == "base64"
            return httpx.Response(
                201, json={"sha": self._store_blob(base64.b64decode(body["content"]))}
            )
        if method == "POST" and rest == "/git/trees":
            base = self.trees.get(body["base_tree"])
            if base is None:
                return httpx.Response(422, json={"message": "base tree not found"})
            entries = dict(base)
            for entry in body["tree"]:
                assert entry["mode"] == "100644"
                assert entry["type"] == "blob"
                assert entry["sha"] in self.blobs
                entries[entry["path"]] = entry["sha"]
            return httpx.Response(201, json={"sha": self._store_tree(entries)})
        if method == "POST" and rest == "/git/commits":
            parents: list[str] = body["parents"]
            if body["tree"] not in self.trees or any(p not in self.commits for p in parents):
                return httpx.Response(422, json={"message": "Validation Failed"})
            sha = _sha(
                b"commit",
                body["message"].encode(),
                body["tree"].encode(),
                *[p.encode() for p in parents],
            )
            self.commits[sha] = {
                "tree": body["tree"],
                "parents": parents,
                "message": body["message"],
            }
            return httpx.Response(201, json={"sha": sha})
        if method == "POST" and rest == "/git/refs":
            name = body["ref"].removeprefix("refs/heads/")
            if name in self.refs:
                return httpx.Response(422, json={"message": "Reference already exists"})
            if body["sha"] not in self.commits:
                return httpx.Response(422, json={"message": "Object does not exist"})
            self.refs[name] = body["sha"]
            return httpx.Response(201, json={"ref": body["ref"], "object": {"sha": body["sha"]}})
        if method == "DELETE" and (found := re.fullmatch(r"/git/refs/heads/(.+)", rest)):
            if self.refs.pop(found.group(1), None) is None:
                return _missing()
            return httpx.Response(204)
        if method == "GET" and rest == "/pulls":
            head = request.url.params.get("head", "").split(":", 1)[-1]
            listed = [
                {key: value for key, value in pull.items() if key != "merged"}
                for pull in self.pulls
                if pull["head"]["ref"] == head or "head" not in request.url.params
            ]
            return httpx.Response(200, json=listed)
        if method == "POST" and rest == "/pulls":
            if body["head"] not in self.refs or body["base"] not in self.refs:
                return httpx.Response(422, json={"message": "Validation Failed"})
            number = len(self.pulls) + 1
            self.pulls.append(
                {
                    "number": number,
                    "html_url": f"https://github.com/{OWNER}/{NAME}/pull/{number}",
                    "state": "open",
                    "merged_at": None,
                    "title": body["title"],
                    "body": body["body"],
                    "head": {"ref": body["head"]},
                    "base": {"ref": body["base"]},
                }
            )
            return httpx.Response(201, json=self.pulls[-1])
        if method == "GET" and (found := re.fullmatch(r"/pulls/(\d+)", rest)):
            index = int(found.group(1)) - 1
            if index >= len(self.pulls):
                return _missing()
            pull = self.pulls[index]
            return httpx.Response(200, json={**pull, "merged": pull["merged_at"] is not None})
        if method == "GET" and (found := re.fullmatch(r"/contents/(.+)", rest)):
            head = self.refs.get(request.url.params.get("ref", BASE))
            if head is None:
                return _missing()
            blob = self.trees[self.commits[head]["tree"]].get(found.group(1))
            if blob is None:
                return _missing()
            content = self.blobs[blob]
            real = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
            return httpx.Response(200, json={"type": "file", "path": found.group(1), "sha": real})
        return _missing()
