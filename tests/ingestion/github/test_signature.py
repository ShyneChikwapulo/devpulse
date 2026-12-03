import pytest

from devpulse.ingestion.github.signature import SIGNATURE_PREFIX, sign, verify_signature

SECRET = b"It's a Secret to Everybody"
BODY = b"Hello, World!"
PUBLISHED = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"


def test_signing_matches_the_value_published_in_githubs_documentation() -> None:
    assert sign(SECRET, BODY) == PUBLISHED


def test_a_correct_signature_is_accepted() -> None:
    assert verify_signature(SECRET, BODY, PUBLISHED)


def test_a_tampered_body_is_rejected() -> None:
    assert not verify_signature(SECRET, BODY + b"!", PUBLISHED)


def test_the_wrong_secret_is_rejected() -> None:
    assert not verify_signature(b"another secret", BODY, PUBLISHED)


def test_a_missing_header_is_rejected() -> None:
    assert not verify_signature(SECRET, BODY, None)


def test_a_header_without_the_prefix_is_rejected() -> None:
    assert not verify_signature(SECRET, BODY, PUBLISHED.removeprefix(SIGNATURE_PREFIX))


def test_a_header_with_non_ascii_text_is_rejected_without_error() -> None:
    assert not verify_signature(SECRET, BODY, "sha256=\u00e9")


def test_an_empty_secret_is_a_configuration_error() -> None:
    with pytest.raises(ValueError, match="secret"):
        verify_signature(b"", BODY, PUBLISHED)
