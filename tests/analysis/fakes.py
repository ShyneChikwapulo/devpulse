from collections.abc import Sequence

from devpulse.analysis.providers import ProviderReply, ProviderRequest


class ScriptedProvider:
    """A provider that answers from a list, in order, and raises the exceptions in it."""

    name = "scripted"

    def __init__(self, replies: Sequence[str | Exception], model: str = "scripted-1") -> None:
        self._replies = list(replies)
        self._model = model
        self.requests: list[ProviderRequest] = []

    def generate(self, request: ProviderRequest) -> ProviderReply:
        self.requests.append(request)
        if not self._replies:
            raise AssertionError("the provider was asked more often than the test expected")
        reply = self._replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return ProviderReply(text=reply, model=self._model, input_tokens=100, output_tokens=50)
