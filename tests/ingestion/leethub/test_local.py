from pathlib import Path

import pytest

from devpulse.ingestion.leethub.local import DirectoryReader


def test_reads_a_file_from_the_checkout(tmp_path: Path) -> None:
    (tmp_path / "0001-two-sum").mkdir()
    (tmp_path / "0001-two-sum" / "README.md").write_text("hello", encoding="utf-8")
    assert DirectoryReader(tmp_path).read_text("0001-two-sum/README.md", "any-ref") == "hello"


def test_a_missing_file_raises_file_not_found(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError):
        DirectoryReader(tmp_path).read_text("missing.md", "ref")


def test_paths_outside_the_checkout_are_refused(tmp_path: Path) -> None:
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    checkout = tmp_path / "repo"
    checkout.mkdir()
    with pytest.raises(FileNotFoundError):
        DirectoryReader(checkout).read_text("../secret.txt", "ref")
