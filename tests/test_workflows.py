import re
from pathlib import Path
from typing import Any

import pytest
import yaml

WORKFLOWS = Path(__file__).parents[1] / ".github" / "workflows"
ALLOWED_SECRETS = {
    "DEVPULSE_DATABASE_URL",
    "DEVPULSE_GEMINI_API_KEY",
    "DEVPULSE_PORTFOLIO_REPOSITORY",
    "DEVPULSE_PORTFOLIO_APP_CLIENT_ID",
    "DEVPULSE_PORTFOLIO_APP_PRIVATE_KEY",
    "DEVPULSE_LINKEDIN_ACCESS_TOKEN",
    "DEVPULSE_LINKEDIN_MEMBER_ID",
    "DEVPULSE_CLOUDFLARE_ACCOUNT_ID",
    "DEVPULSE_CLOUDFLARE_API_TOKEN",
}
PUBLIC_SETTINGS = {
    "DEVPULSE_OWNER_ID",
    "DEVPULSE_GITHUB_REPOSITORY",
    "DEVPULSE_PORTFOLIO_BASE_BRANCH",
    "DEVPULSE_ANALYSIS_PROVIDER",
    "DEVPULSE_GEMINI_MODEL",
    "DEVPULSE_AUTO_APPROVE",
    "DEVPULSE_PUBLISH_AT",
    "DEVPULSE_TIMEZONE",
    "DEVPULSE_RASTERIZER",
    "DEVPULSE_CHROME_NO_SANDBOX",
    "DEVPULSE_HIDE_LINKS",
    "DEVPULSE_LINKEDIN_FROM",
    "DEVPULSE_LINKEDIN_LINK_URL",
    "DEVPULSE_FALLBACK_PROVIDER",
}


def source() -> str:
    return (WORKFLOWS / "tick.yml").read_text(encoding="utf-8")


def workflow() -> dict[Any, Any]:
    data = yaml.safe_load(source())
    assert isinstance(data, dict)
    return data


def tick_job() -> dict[str, Any]:
    job = workflow()["jobs"]["tick"]
    assert isinstance(job, dict)
    return job


def triggers() -> dict[str, Any]:
    data = workflow()
    found = data.get("on", data.get(True))
    assert isinstance(found, dict)
    return found


def minutes() -> list[int]:
    result: list[int] = []
    for entry in triggers()["schedule"]:
        field = str(entry["cron"]).split()[0]
        result += [int(part) for part in field.split(",")]
    return sorted(result)


def test_it_runs_on_a_schedule_and_by_hand() -> None:
    assert "schedule" in triggers()
    assert "workflow_dispatch" in triggers()


def test_it_never_starts_at_the_top_of_the_hour_and_never_closer_than_five_minutes() -> None:
    values = minutes()
    assert values
    assert 0 not in values
    wrapped = [*values, values[0] + 60]
    assert all(later - earlier >= 5 for earlier, later in zip(wrapped, wrapped[1:], strict=False))


def test_it_may_only_read_the_repository() -> None:
    assert workflow()["permissions"] == {"contents": "read"}


def test_runs_wait_for_each_other_and_are_never_cancelled() -> None:
    concurrency = workflow()["concurrency"]
    assert concurrency["group"] == "devpulse-tick"
    assert concurrency["cancel-in-progress"] is False


def test_a_run_has_a_time_limit() -> None:
    assert 1 <= tick_job()["timeout-minutes"] <= 30


def test_secrets_are_only_given_to_the_steps_that_need_them() -> None:
    assert "secrets." not in str(tick_job()["env"])
    for step in tick_job()["steps"]:
        if "secrets." in str(step.get("env", {})):
            assert "uses" not in step, step


def test_only_known_secrets_are_used() -> None:
    used = set(re.findall(r"secrets\.([A-Za-z0-9_]+)", source()))
    assert used == ALLOWED_SECRETS


def test_only_the_token_expiry_is_read_from_a_variable() -> None:
    used = set(re.findall(r"vars\.([A-Za-z0-9_]+)", source()))
    assert used == {"DEVPULSE_LINKEDIN_TOKEN_EXPIRES"}


def test_the_log_of_a_public_repository_hides_links_and_names() -> None:
    env = tick_job()["env"]
    assert env["DEVPULSE_HIDE_LINKS"] == "true"
    assert env["DEVPULSE_RASTERIZER"] == "chrome"


def test_every_action_is_pinned_to_a_version() -> None:
    uses = re.findall(r"uses:\s*(\S+)", source())
    assert uses
    assert all("@v" in item for item in uses)


@pytest.mark.parametrize("forbidden", ["set -x", "printenv", "env |", "env>", "echo $DEVPULSE"])
def test_nothing_prints_the_environment(forbidden: str) -> None:
    assert forbidden not in source()


def test_the_database_step_sends_its_output_nowhere() -> None:
    steps = [s for s in tick_job()["steps"] if "db.migrate" in str(s.get("run", ""))]
    assert len(steps) == 1
    assert "> /dev/null" in steps[0]["run"]


def test_only_settings_that_may_be_public_are_written_in_the_file() -> None:
    """GitHub prints a step's environment at the top of its log, and the file is public."""
    assert set(tick_job()["env"]) <= PUBLIC_SETTINGS


def test_the_private_portfolio_repository_comes_from_a_secret() -> None:
    assert "DEVPULSE_PORTFOLIO_REPOSITORY" not in tick_job()["env"]
    assert "DEVPULSE_PORTFOLIO_REPOSITORY: ${{ secrets.DEVPULSE_PORTFOLIO_REPOSITORY }}" in source()
