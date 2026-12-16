from pathlib import Path

import pytest
from pydantic import ValidationError

from devpulse.publish.settings import PublishSettings


def test_a_blank_notification_repository_means_off(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVPULSE_NOTIFY_REPOSITORY", "")
    assert PublishSettings().notify_repository is None


def test_a_repository_name_is_accepted(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVPULSE_NOTIFY_REPOSITORY", "owner/repo")
    assert PublishSettings().notify_repository == "owner/repo"


def test_a_name_that_is_not_owner_slash_repo_is_rejected(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("DEVPULSE_NOTIFY_REPOSITORY", "just-a-name")
    with pytest.raises(ValidationError):
        PublishSettings()
