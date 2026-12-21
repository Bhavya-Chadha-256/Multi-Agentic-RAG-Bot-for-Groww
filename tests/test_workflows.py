"""The scheduled workflows (Implementation task 1.8; EdgeCase JOB-01)."""

from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


@pytest.mark.parametrize("name", ["daily.yml", "weekly.yml", "freshness.yml"])
def test_jobs_share_one_writer_group_and_never_receive_the_mcp_token(name: str) -> None:  # JOB-01, rule 3
    text = (WORKFLOWS / name).read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    assert workflow["concurrency"] == {"group": "pipeline-db-writer", "cancel-in-progress": False}
    assert "workflow_dispatch" in workflow[True]  # PyYAML reads the "on" key as True
    assert "MCP_AUTH_TOKEN" not in text and "git add pipeline.db" in text and "app.db" not in text


def test_the_schedules_match_the_brief() -> None:
    crons = {
        name: yaml.safe_load((WORKFLOWS / name).read_text())[True]["schedule"][0]["cron"]
        for name in ("daily.yml", "weekly.yml", "freshness.yml")
    }
    assert crons == {"daily.yml": "17 1 * * *", "weekly.yml": "23 2 * * 1", "freshness.yml": "43 1 * * *"}
    assert all(cron.split()[0] not in ("0", "30") for cron in crons.values())  # off the hour: never dropped
