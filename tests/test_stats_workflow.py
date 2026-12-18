import re
from pathlib import Path
from typing import Any

import yaml

SOURCE = (Path(__file__).parents[1] / ".github" / "workflows" / "stats.yml").read_text(
    encoding="utf-8"
)


def workflow() -> dict[Any, Any]:
    data = yaml.safe_load(SOURCE)
    assert isinstance(data, dict)
    return data


def test_it_runs_only_when_started_by_hand() -> None:
    data = workflow()
    triggers = data.get("on", data.get(True))
    assert isinstance(triggers, dict)
    assert set(triggers) == {"workflow_dispatch"}


def test_it_may_only_read() -> None:
    permissions = workflow()["permissions"]
    assert permissions
    assert set(permissions.values()) == {"read"}


def test_the_database_address_is_its_only_secret_and_only_a_step_gets_it() -> None:
    assert set(re.findall(r"secrets\.([A-Za-z0-9_]+)", SOURCE)) == {"DEVPULSE_DATABASE_URL"}
    job = workflow()["jobs"]["stats"]
    assert "secrets." not in str(job["env"])
    for step in job["steps"]:
        if "secrets." in str(step.get("env", {})):
            assert "uses" not in step, step


def test_every_action_is_pinned_to_a_version() -> None:
    uses = re.findall(r"uses:\s*(\S+)", SOURCE)
    assert uses
    assert all("@v" in item for item in uses)
