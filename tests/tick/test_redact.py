import io
import logging
from pathlib import Path

import pytest
from pydantic import SecretStr

from devpulse.jobs.settings import WorkerSettings
from devpulse.tick.cli import database_names
from devpulse.tick.redact import Redactor, install_log_redaction

REPO = "ShyneChikwapulo/Shine-Portfolio-V2"
URL = f"https://github.com/{REPO}/pull/8"


def redactor() -> Redactor:
    return Redactor(enabled=True, hidden=[REPO])


def logger_with(stream: io.StringIO) -> logging.Logger:
    handler = logging.StreamHandler(stream)
    handler.setFormatter(logging.Formatter("%(levelname)s %(message)s"))
    logger = logging.getLogger("redact-test")
    logger.handlers = [handler]
    logger.propagate = False
    logger.setLevel(logging.INFO)
    return logger


def test_a_link_is_hidden() -> None:
    assert redactor()(f"opened pull request #8: {URL}") == "opened pull request #8: [link hidden]"


def test_a_name_without_a_link_is_hidden() -> None:
    assert redactor()(f"branch main was not found in {REPO}") == (
        "branch main was not found in [hidden]"
    )


def test_text_with_neither_is_unchanged() -> None:
    assert redactor()("12 job(s) processed") == "12 job(s) processed"


def test_brackets_and_quotes_around_a_link_are_kept() -> None:
    text = f"see ({URL}) and '{URL}' and <{URL}>"
    assert redactor()(text) == "see ([link hidden]) and '[link hidden]' and <[link hidden]>"


def test_a_redactor_that_is_not_enabled_changes_nothing() -> None:
    text = f"{URL} {REPO}"
    assert Redactor(enabled=False, hidden=[REPO])(text) == text


def test_an_empty_name_is_ignored() -> None:
    assert Redactor(enabled=True, hidden=[""])("abc") == "abc"


def test_log_output_including_a_traceback_is_redacted() -> None:
    stream = io.StringIO()
    logger = logger_with(stream)
    install_log_redaction(redactor(), logger)
    try:
        raise RuntimeError(f"failed at {URL}")
    except RuntimeError:
        logger.exception("could not open %s", URL)
    text = stream.getvalue()
    assert URL not in text
    assert REPO not in text
    assert "ERROR could not open [link hidden]" in text
    assert "RuntimeError: failed at [link hidden]" in text


def test_installing_again_replaces_the_redactor_instead_of_stacking_one() -> None:
    stream = io.StringIO()
    logger = logger_with(stream)
    install_log_redaction(redactor(), logger)
    install_log_redaction(Redactor(enabled=True, hidden=["two"]), logger)
    logger.info("one %s two", REPO)
    assert stream.getvalue().strip() == f"INFO one {REPO} [hidden]"


def test_a_redactor_that_is_not_enabled_leaves_the_handlers_alone() -> None:
    stream = io.StringIO()
    logger = logger_with(stream)
    before = logger.handlers[0].formatter
    install_log_redaction(Redactor(enabled=False, hidden=[REPO]), logger)
    assert logger.handlers[0].formatter is before


def test_the_database_host_and_password_are_names_to_hide(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    url = "postgresql+psycopg://neon_user:s3cr3t-pass@ep-abc.example.com/neondb?sslmode=require"
    names = database_names(WorkerSettings(database_url=SecretStr(url)))
    assert names == ["ep-abc.example.com", "s3cr3t-pass"]
    hide = Redactor(enabled=True, hidden=names)
    assert hide("FATAL at ep-abc.example.com with s3cr3t-pass") == "FATAL at [hidden] with [hidden]"


def test_a_database_without_a_password_only_gives_its_host(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.chdir(tmp_path)
    url = "postgresql+psycopg://devpulse@127.0.0.1:5433/devpulse"
    assert database_names(WorkerSettings(database_url=SecretStr(url))) == ["127.0.0.1"]
