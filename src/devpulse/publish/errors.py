class PublishError(Exception):
    """Base class for everything that can go wrong while preparing or publishing a post."""


class PublishRateLimited(PublishError):
    """GitHub asked us to wait. The same request can work later."""

    def __init__(self, message: str, retry_after_seconds: float | None = None) -> None:
        super().__init__(message)
        self.retry_after_seconds = retry_after_seconds


class PublishUnavailable(PublishError):
    """Something failed that is worth trying again: the network, GitHub or the browser."""

    transient = True


class PublishRejected(PublishError):
    """The request cannot succeed as it is, such as a wrong token or a missing permission."""


class PostNotPublishable(PublishRejected):
    """The post itself cannot be turned into files, for example code too long for any card."""
