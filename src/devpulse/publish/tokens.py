from collections.abc import Sequence
from typing import Protocol


class TokenSource(Protocol):
    """Where the portfolio client gets its credentials. It is asked again for every request."""

    def token(self) -> str: ...

    def secrets(self) -> Sequence[str]:
        """Everything that must be removed from messages. It never makes a request."""
        ...

    def description(self) -> str: ...


class StaticToken:
    """A credential that never changes, such as a personal access token."""

    def __init__(self, value: str) -> None:
        self._value = value

    def token(self) -> str:
        return self._value

    def secrets(self) -> Sequence[str]:
        return (self._value,)

    def description(self) -> str:
        return "a personal access token"
