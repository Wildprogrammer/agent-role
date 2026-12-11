from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from agent_workflow_hub.frontmatter import parse_markdown
from agent_workflow_hub.specialized_agent_deployment.filesystem import MANAGED_MARKER
from agent_workflow_hub.specialized_agent_deployment.service import (
    DeploymentService,
    DeploymentServiceError,
    StaleDeploymentConfirmation,
)


@pytest.fixture
def workbuddy(tmp_path: Path):
    hub = tmp_path / "hub"
    source = hub / "workflows" / "demo" / "SKILL.md"
    source.parent.mkdir(parents=True)
    source.write_text(
        "---\nname: demo\ndescription: Synthetic fixture workflow.\n---\n\n# Demo\n",
        encoding="utf-8",
    )
    workspace = tmp_path / "project with spaces"
    workspace.mkdir()
    request = {
        "schema_version": "1.0",
        "host": "workbuddy",
        "mode": "create",
        "deployment_id": "wb-fixture",
        "agent_id": "demo-agent",
        "display_name": "Demo Agent",
        "purpose": "Synthetic WorkBuddy verification.",
        "primary_workflow": "demo",
        "related_workflows": [],
        "auxiliary_skills": [],
        "workdir": str(workspace),
        "config_refs": [],
        "host_options": {},
    }
    request_path = tmp_path / "request.json"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    manifest_path = hub / "workflows/specialized-agent-deployment/outputs/wb-fixture/deployment-manifest.json"
    target = workspace / ".workbuddy/skills/demo-agent"
    return hub, source, request, request_path, target, manifest_path


def test_workbuddy_create_and_repeatable_update(workbuddy):
    hub, source, request, request_path, target, manifest_path = workbuddy
    service = DeploymentService()
    plan = service.preview(hub, request_path)
    assert plan.status == "planned"
    assert not target.parent.exists()
    result = service.apply(hub, manifest_path, plan.plan_sha256)
    assert result.status == "partially_verified"
    assert service.verify(hub, manifest_path, None).static["status"] == "verified"
    snapshot = target / "references/skills/demo/SKILL.md"
    assert snapshot.read_bytes() == source.read_bytes()
    head, body = parse_markdown(target / "SKILL.md")
    assert head["name"] == "demo-agent"
    assert str(snapshot) in body
    assert str(hub) in body

    request["mode"] = "update"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    source.write_bytes(source.read_bytes() + b"\nUpdated fixture.\n")
    for _ in range(3):
        plan = service.preview(hub, request_path)
        assert service.apply(hub, manifest_path, plan.plan_sha256).status == "partially_verified"
    assert snapshot.read_bytes() == source.read_bytes()


def test_workbuddy_blocks_races_and_detects_local_drift(workbuddy):
    hub, _, request, request_path, target, manifest_path = workbuddy
    service = DeploymentService()
    plan = service.preview(hub, request_path)
    target.mkdir(parents=True)
    entry = target / "SKILL.md"
    entry.write_text("not owned", encoding="utf-8")
    with pytest.raises(StaleDeploymentConfirmation):
        service.apply(hub, manifest_path, plan.plan_sha256)
    assert entry.read_text(encoding="utf-8") == "not owned"
    entry.unlink()
    target.rmdir()

    assert service.apply(hub, manifest_path, plan.plan_sha256).status == "partially_verified"
    extra = target / "references/skills/demo/unplanned.txt"
    extra.write_text("unexpected", encoding="utf-8")
    assert service.verify(hub, manifest_path, None).status == "failed"
    request["mode"] = "update"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    with pytest.raises(DeploymentServiceError, match="snapshot contains unmanaged files"):
        service.preview(hub, request_path)
    extra.unlink()

    marker = target / MANAGED_MARKER
    document = json.loads(marker.read_bytes())
    entry.write_text("edited", encoding="utf-8")
    document["files"]["SKILL.md"] = hashlib.sha256(entry.read_bytes()).hexdigest()
    marker.write_text(json.dumps(document), encoding="utf-8")
    assert service.verify(hub, manifest_path, None).status == "failed"
    request["mode"] = "update"
    request_path.write_text(json.dumps(request), encoding="utf-8")
    with pytest.raises(DeploymentServiceError, match="Hub deployment receipt"):
        service.preview(hub, request_path)


def test_workbuddy_mcp_selection_is_guidance_only(workbuddy):
    hub, source, _, request_path, target, _ = workbuddy
    source.write_text(
        source.read_text(encoding="utf-8").replace(
            "\n---\n", "\nmetadata:\n  entrypoints: '{\"mcp\":\"demo-mcp\"}'\n---\n", 1
        ),
        encoding="utf-8",
    )
    result = DeploymentService().preview(hub, request_path)
    assert result.status == "guidance_only"
    assert result.host_facts.facts["missing_mcp_workflows"] == ("demo",)
    assert not target.parent.exists()



def test_workbuddy_rejects_env_before_staging(workbuddy):
    hub, source, _, request_path, target, _ = workbuddy
    (source.parent / ".ENV").write_text("SYNTHETIC=fixture", encoding="utf-8")
    with pytest.raises(DeploymentServiceError, match="not a deployable Skill resource"):
        DeploymentService().preview(hub, request_path)
    assert not (hub / "workspace").exists()
    assert not target.parent.exists()


def test_workbuddy_can_retry_clean_create_rollback(workbuddy, monkeypatch):
    from agent_workflow_hub.specialized_agent_deployment import filesystem

    hub, _, _, request_path, target, manifest_path = workbuddy
    service = DeploymentService()
    plan = service.preview(hub, request_path)
    original = filesystem._atomic_replace

    def fail_on_activation(path, content):
        if path == target / "SKILL.md":
            raise OSError("synthetic WorkBuddy write failure")
        return original(path, content)

    with monkeypatch.context() as patch:
        patch.setattr(filesystem, "_atomic_replace", fail_on_activation)
        with pytest.raises(DeploymentServiceError, match="managed transaction failed"):
            service.apply(hub, manifest_path, plan.plan_sha256)
    assert not target.exists()
    plan = service.preview(hub, request_path)
    assert service.apply(hub, manifest_path, plan.plan_sha256).status == "partially_verified"
