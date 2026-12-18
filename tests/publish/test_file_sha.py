import httpx
import pytest

from devpulse.publish.errors import PublishError
from devpulse.publish.github import PortfolioRepository, git_blob_sha
from tests.publish import fake_github as gh


def repository(fake: gh.FakeGitHub, token: str = gh.TOKEN) -> PortfolioRepository:
    client = httpx.Client(transport=httpx.MockTransport(fake))
    return PortfolioRepository(f"{gh.OWNER}/{gh.NAME}", token, client=client)


def test_the_hash_is_the_one_git_computes() -> None:
    assert git_blob_sha(b"") == "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
    assert git_blob_sha(b"hello\n") == "ce013625030ba8dba906f756967f9e9ca394464a"


def test_a_file_on_the_branch_gives_its_hash() -> None:
    fake = gh.FakeGitHub({"public/feed/a.webp": b"hello\n"})
    found = repository(fake).file_sha("public/feed/a.webp", gh.BASE)
    assert found == git_blob_sha(b"hello\n")


def test_a_missing_file_or_branch_gives_none() -> None:
    fake = gh.FakeGitHub({"public/feed/a.webp": b"hello\n"})
    assert repository(fake).file_sha("public/feed/b.webp", gh.BASE) is None
    assert repository(fake).file_sha("public/feed/a.webp", "no-such-branch") is None


def test_a_refused_request_is_an_error() -> None:
    fake = gh.FakeGitHub({"public/feed/a.webp": b"hello\n"})
    with pytest.raises(PublishError):
        repository(fake, "another-token").file_sha("public/feed/a.webp", gh.BASE)
