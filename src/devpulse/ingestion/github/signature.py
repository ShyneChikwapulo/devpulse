import hashlib
import hmac

SIGNATURE_PREFIX = "sha256="


def sign(secret: bytes, body: bytes) -> str:
    digest = hmac.new(secret, body, hashlib.sha256).hexdigest()
    return f"{SIGNATURE_PREFIX}{digest}"


def verify_signature(secret: bytes, body: bytes, header: str | None) -> bool:
    """Check the X-Hub-Signature-256 header of a webhook delivery against its raw body.

    The comparison takes constant time. A missing header or one without the sha256= prefix is
    simply invalid. An empty secret is a configuration error and raises.
    """
    if not secret:
        raise ValueError("the webhook secret must not be empty")
    if header is None or not header.startswith(SIGNATURE_PREFIX):
        return False
    return hmac.compare_digest(sign(secret, body).encode(), header.encode())
