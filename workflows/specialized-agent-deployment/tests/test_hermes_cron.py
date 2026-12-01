from __future__ import annotations

import json
from pathlib import Path

import pytest

from agent_workflow_hub.specialized_agent_deployment.contracts import DeploymentRequest
from agent_workflow_hub.specialized_agent_deployment.hosts.hermes_cron import (
    HermesCronError,
    cron_argv,
    managed_cron_facts,
    parse_cron_specs,
    verify_cron_jobs,
)


def _request(tmp_path: Path, jobs: object) -> DeploymentRequest:
    return DeploymentRequest(
        schema_version="1.0",
        deployment_id="hermes-fixture",
        agent_id="fixture-agent",
        display_name="Fixture Agent",
        purpose="fixture",
        host="hermes",
        mode="create",
        primary_workflow="primary-flow",
        related_workflows=(),
        auxiliary_skills=(),
        workdir=str((tmp_path / "work").resolve()),
        config_refs=(),
        host_options={"cron_jobs": jobs},
    )


def test_cron_spec_is_closed_and_builds_official_cli(tmp_path: Path) -> None:
    requested = _request(tmp_path, [{
        "id": "daily-sync",
        "schedule": "0 4 * * *",
        "prompt": "同步知识库",
        "timezone": "Asia/Shanghai",
        "skills": ["memory-sync"],
        "catch_up": True,
        "continuity": True,
    }])
    spec = parse_cron_specs(requested)[0]
    argv = cron_argv(requested, spec, existing_job_id=None)

    assert argv[:5] == ("hermes", "--profile", "fixture-agent", "cron", "create")
    assert "agent-workflow-hub-hermes-fixture-daily-sync" in argv
    assert argv[argv.index("--timezone") + 1] == "Asia/Shanghai"
    assert "--continuity" in argv

    with pytest.raises(HermesCronError):
        parse_cron_specs(_request(tmp_path, [{
            "id": "daily-sync", "schedule": "daily", "prompt": "x",
            "timezone": "Asia/Shanghai", "unknown": True,
        }]))


def test_cron_facts_and_verify_use_owned_name_not_terminal_table(tmp_path: Path) -> None:
    requested = _request(tmp_path, [{
        "id": "daily-sync", "schedule": "0 4 * * *", "prompt": "同步知识库",
        "timezone": "Asia/Shanghai", "paused": False,
    }])
    spec = parse_cron_specs(requested)[0]
    store = tmp_path / "cron/jobs.json"
    store.parent.mkdir()
    store.write_text(json.dumps({"jobs": [{
        "id": "abc123",
        "name": spec.managed_name(requested.deployment_id),
        "schedule_display": spec.schedule,
        "prompt": spec.prompt,
        "timezone": spec.timezone,
        "deliver": "local",
        "failure_deliver": None,
        "catch_up": False,
        "skills": [],
        "continuity": False,
        "enabled": True,
    }]}), encoding="utf-8")

    facts = managed_cron_facts(requested, (spec,), store)

    assert facts[0]["existing_job_id"] == "abc123"
    assert verify_cron_jobs(requested, (spec,), store)
