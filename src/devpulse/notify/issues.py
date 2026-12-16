from typing import Any

import httpx

API_URL = "https://api.github.com"
API_VERSION = "2022-11-28"
TIMEOUT_SECONDS = 30.0
MAX_MESSAGE_CHARS = 200


class NotifyError(Exception):
    """GitHub refused or did not answer. The next tick tries again."""

    transient = True


def _message(response: httpx.Response) -> str:
    try:
        data = response.json()
    except ValueError:
        return ""
    text = data.get("message") if isinstance(data, dict) else None
    return str(text)[:MAX_MESSAGE_CHARS] if text else ""


class IssueNotifier:
    """Opens issues in one repository, and finds out whether an issue was opened already."""

    def __init__(
        self,
        repository: str,
        token: str,
        *,
        client: httpx.Client | None = None,
        base_url: str = API_URL,
    ) -> None:
        self._repository = repository
        self._token = token
        self._client = client or httpx.Client(timeout=TIMEOUT_SECONDS)
        self._base = base_url.rstrip("/")

    def _send(self, method: str, path: str, **kwargs: Any) -> Any:
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
        }
        try:
            response = self._client.request(
                method, f"{self._base}{path}", headers=headers, **kwargs
            )
        except httpx.HTTPError as error:
            raise NotifyError(f"could not reach GitHub: {type(error).__name__}") from error
        if response.status_code >= 400:
            raise NotifyError(f"GitHub answered {response.status_code}: {_message(response)}")
        return response.json()

    def has_issue(self, title: str) -> bool:
        """True when an issue with exactly this title exists, open or closed."""
        query = f'repo:{self._repository} is:issue in:title "{title}"'
        data = self._send("GET", "/search/issues", params={"q": query, "per_page": 30})
        items = data.get("items", []) if isinstance(data, dict) else []
        return any(isinstance(item, dict) and item.get("title") == title for item in items)

    def open_issue(self, title: str, body: str) -> None:
        self._send("POST", f"/repos/{self._repository}/issues", json={"title": title, "body": body})
