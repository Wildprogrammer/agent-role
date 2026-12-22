from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

from agent_workflow_hub.specialized_agent_deployment.contracts import DeploymentRequest
from agent_workflow_hub.specialized_agent_deployment.contracts import DeploymentContractError
from agent_workflow_hub.specialized_agent_deployment.sources import snapshot_composition


def fixture_request(tmp_path):
    hub = tmp_path / "hub"
    skill = hub / "workflows/primary-flow/SKILL.md"
    skill.parent.mkdir(parents=True)
    skill.write_text("---\nname: primary-flow\ndescription: fixture\n---\n# Use\n", encoding="utf-8")
    asset = skill.parent / "assets/template.txt"
    asset.parent.mkdir()
    asset.write_bytes(b"resource")
    source = hub / "src/agent_workflow_hub/__init__.py"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"VALUE = 1\n")
    (hub / "SKILL.md").write_text("root", encoding="utf-8")
    (hub / "pyproject.toml").write_text('[build-system]\nrequires=["setuptools>=75"]\nbuild-backend="setuptools.build_meta"\n[project]\nname="agent-workflow-hub"\nversion="0.1.0"\ndependencies=["mcp>=1"]\n', encoding="utf-8")
    for relative in ("src/agent_workflow_hub/__pycache__/bad.pyc", "workflows/primary-flow/outputs/private.ini", "workflows/primary-flow/tests/test_private.py", ".env", "docs/private.md"):
        p = hub / relative
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(b"DO NOT SHIP")
    wheels = tmp_path / "wheels"
    wheels.mkdir()
    (wheels / "dependency-1-py3-none-any.whl").write_bytes(b"wheel fixture")
    request = DeploymentRequest.from_mapping({
        "schema_version": "1.0", "deployment_id": "fixture", "agent_id": "fixture-agent",
        "display_name": "Fixture", "purpose": "test", "host": "deepseek-harness", "mode": "create",
        "primary_workflow": "primary-flow", "related_workflows": [], "auxiliary_skills": [],
        "workdir": str(tmp_path), "config_refs": [], "host_options": {},
        "runtime": {"python": str(Path(sys._base_executable).resolve()), "wheelhouse": str(wheels), "destination": str(tmp_path / "releases/v1")},
    })
    return hub, request


def runtime_request(tmp_path, runtime):
    hub, original = fixture_request(tmp_path)
    data = original.to_mapping()
    data["runtime"] = runtime
    return hub, DeploymentRequest.from_mapping(data)


def test_system_source_runtime_uses_local_wheelhouse(tmp_path):
    _, request = runtime_request(tmp_path, {
        "mode": "system-source", "python": str(Path(sys._base_executable).resolve()),
        "wheelhouse": str(tmp_path / "wheels"),
        "destination": str(tmp_path / "system-release"),
    })
    assert request.runtime["mode"] == "system-source"
    assert request.runtime["wheelhouse"].endswith("wheels")
    assert request.runtime["requirement_locks"] == ()


def test_runtime_requirement_locks_are_absolute_unique_and_roundtrip(tmp_path):
    lock = tmp_path / "selected.lock"
    lock.write_text("dependency==1 --hash=sha256:" + "0" * 64 + "\n", encoding="utf-8")
    _, request = runtime_request(tmp_path, {
        "mode": "system-source", "python": str(Path(sys._base_executable).resolve()),
        "wheelhouse": str(tmp_path / "wheels"),
        "destination": str(tmp_path / "system-release"),
        "requirement_locks": [str(lock)],
    })
    assert request.runtime["requirement_locks"] == (str(lock),)
    assert request.to_mapping()["runtime"]["requirement_locks"] == [str(lock)]

    data = request.to_mapping()
    data["runtime"]["requirement_locks"] = [str(lock), str(lock)]
    with pytest.raises(DeploymentContractError, match="unique"):
        DeploymentRequest.from_mapping(data)


def test_legacy_wheelhouse_runtime_normalizes_to_isolated(tmp_path):
    _, request = fixture_request(tmp_path)
    assert request.runtime["mode"] == "isolated"


@pytest.mark.parametrize("runtime", [
    {"mode": "isolated", "python": str(Path(sys._base_executable).resolve()), "destination": "ABS"},
    {"mode": "system-source", "python": str(Path(sys._base_executable).resolve()), "destination": "ABS"},
])
def test_runtime_modes_have_closed_fields(tmp_path, runtime):
    runtime = {key: (str(tmp_path / value) if value == "ABS" else value) for key, value in runtime.items()}
    with pytest.raises(DeploymentContractError):
        runtime_request(tmp_path, runtime)


def test_runtime_input_roundtrips_without_changing_legacy_requests(tmp_path):
    _, request = fixture_request(tmp_path)
    assert request.to_mapping()["runtime"]["destination"].endswith("v1")
    data = request.to_mapping()
    del data["runtime"]
    assert "runtime" not in DeploymentRequest.from_mapping(data).to_mapping()


def test_runtime_snapshot_has_code_resources_and_wheels_not_private_outputs(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import plan_runtime
    hub, request = fixture_request(tmp_path)
    plan = plan_runtime(hub, request, snapshot_composition(hub, request))
    paths = {record["path"] for record in plan["files"]}
    assert "hub/src/agent_workflow_hub/__init__.py" in paths
    assert "hub/workflows/primary-flow/assets/template.txt" in paths
    assert "wheelhouse/dependency-1-py3-none-any.whl" in paths
    assert not any("private" in path or "__pycache__" in path or path.endswith(".env") for path in paths)
    assert not Path(request.runtime["destination"]).exists()


def test_runtime_places_external_skills_in_the_external_catalog(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import plan_runtime

    hub, original = fixture_request(tmp_path)
    auxiliary = tmp_path / "fixture-auxiliary"
    auxiliary.mkdir()
    (auxiliary / "SKILL.md").write_text(
        "---\nname: fixture-auxiliary\ndescription: fixture\n---\n# Use\n",
        encoding="utf-8",
    )
    request = DeploymentRequest.from_mapping(original.to_mapping() | {
        "auxiliary_skills": [{
            "name": "fixture-auxiliary",
            "source_kind": "external-skill",
            "source": str(auxiliary),
            "reason": "runtime regression fixture",
        }],
    })

    plan = plan_runtime(hub, request, snapshot_composition(hub, request))
    paths = {record["path"] for record in plan["files"]}
    assert "hub/external-skills/fixture-auxiliary/SKILL.md" in paths
    assert "hub/workflows/fixture-auxiliary/SKILL.md" not in paths
    assert "hub/workflows/primary-flow/SKILL.md" in paths


def test_runtime_source_or_wheel_change_changes_plan(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import plan_runtime
    hub, request = fixture_request(tmp_path)
    snapshots = snapshot_composition(hub, request)
    first = plan_runtime(hub, request, snapshots)
    (hub / "src/agent_workflow_hub/__init__.py").write_bytes(b"VALUE = 2\n")
    second = plan_runtime(hub, request, snapshots)
    assert first["sha256"] != second["sha256"]
    wheel = next(Path(request.runtime["wheelhouse"]).glob("*.whl"))
    wheel.write_bytes(b"changed")
    assert plan_runtime(hub, request, snapshots)["sha256"] != second["sha256"]


def test_runtime_never_takes_over_an_existing_directory(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import plan_runtime, RuntimeBundleError
    hub, request = fixture_request(tmp_path)
    target = Path(request.runtime["destination"])
    target.mkdir(parents=True)
    (target / "user.txt").write_bytes(b"keep")
    with pytest.raises(RuntimeBundleError, match="existing"):
        plan_runtime(hub, request, snapshot_composition(hub, request))
    assert (target / "user.txt").read_bytes() == b"keep"


def test_runtime_commands_install_offline_without_editable_or_shared_site_packages(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import runtime_commands
    hub, request = fixture_request(tmp_path)
    commands = runtime_commands(request.runtime, ["setuptools>=75"])
    assert "--copies" in commands[0] and "venv" in commands[0]
    installs = [argv for argv in commands if "install" in argv]
    assert installs and all("--no-index" in argv for argv in installs)
    assert not any("--system-site-packages" in argv or "-e" in argv for argv in commands)
    assert all(str(hub) not in arg for argv in installs for arg in argv)


def test_system_plan_has_launcher_local_packages_and_no_venv(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import plan_runtime
    hub, request = runtime_request(tmp_path, {
        "mode": "system-source", "python": str(Path(sys._base_executable).resolve()),
        "wheelhouse": str(tmp_path / "wheels"),
        "destination": str(tmp_path / "system-release"),
    })
    plan = plan_runtime(hub, request, snapshot_composition(hub, request))
    assert plan["mode"] == "system-source"
    assert any(item["path"] == "run-workflow-hub.py" for item in plan["files"])
    assert any(item["path"].startswith("wheelhouse/") for item in plan["files"])
    install = next(command for command in plan["commands"] if "install" in command)
    assert "--target" in install
    assert str(Path(request.runtime["destination"]) / "packages") in install
    assert "--no-index" in install and "--ignore-installed" in install
    assert "mcp>=1" in install
    assert not any("venv" in arg for command in plan["commands"] for arg in command)


def test_system_plan_copies_hash_lock_installs_it_and_adds_script_runner(tmp_path):
    lock = tmp_path / "lancedb.lock"
    lock.write_text("lancedb==0.37.1 --hash=sha256:" + "0" * 64 + "\n", encoding="utf-8")
    hub, request = runtime_request(tmp_path, {
        "mode": "system-source", "python": str(Path(sys._base_executable).resolve()),
        "wheelhouse": str(tmp_path / "wheels"),
        "destination": str(tmp_path / "system-release"),
        "requirement_locks": [str(lock)],
    })
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import plan_runtime
    plan = plan_runtime(hub, request, snapshot_composition(hub, request))
    paths = {item["path"] for item in plan["files"]}
    assert "run-workflow-script.py" in paths
    assert "runtime-requirements/00-lancedb.lock" in paths
    locked_install = next(command for command in plan["commands"] if "--require-hashes" in command)
    assert locked_install[-2:] == ["-r", str(Path(request.runtime["destination"]) / "runtime-requirements/00-lancedb.lock")]


def test_system_launcher_prioritizes_deployed_source():
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import launcher_bytes
    launcher = launcher_bytes()
    assert b"sys.path.insert(0" in launcher
    assert b'ROOT / "packages"' in launcher
    assert b'ROOT / "hub" / "src"' in launcher
    assert b"agent_workflow_hub.cli" in launcher


def test_workflow_runner_is_confined_to_deployed_workflows():
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import workflow_runner_bytes
    runner = workflow_runner_bytes()
    assert b'ROOT / "packages"' in runner
    assert b'ROOT / "hub" / "src"' in runner
    assert b'ROOT / "hub" / "workflows"' in runner
    assert b'".." in relative.parts' in runner


def test_runtime_install_failure_does_not_create_ready_receipt(tmp_path, monkeypatch):
    from agent_workflow_hub.specialized_agent_deployment import runtime_bundle as module
    hub, request = fixture_request(tmp_path)
    plan = module.plan_runtime(hub, request, snapshot_composition(hub, request))
    def fail(*args):
        raise module.RuntimeBundleError("offline install failed")
    monkeypatch.setattr(module, "_run", fail)
    with pytest.raises(module.RuntimeBundleError, match="offline install"):
        module.prepare_runtime(plan)
    root = Path(request.runtime["destination"])
    assert (root / "hub/src/agent_workflow_hub/__init__.py").is_file()
    assert not (root / "runtime-ready.json").exists()


def test_system_runtime_verification_ignores_all_install_commands(tmp_path, monkeypatch):
    from agent_workflow_hub.specialized_agent_deployment import runtime_bundle as module

    python = str(Path(sys._base_executable).resolve())
    plan = {
        "mode": "system-source",
        "destination": str(tmp_path / "release"),
        "python": python,
        "files": [],
        "commands": [
            [python, "-I", "-m", "pip", "install", "base-package"],
            [python, "-I", "-m", "pip", "install", "--require-hashes", "locked-package"],
            [python, "-I", "run-workflow-hub.py", "--runtime-probe"],
            [python, "-I", "run-workflow-hub.py", "--help"],
        ],
        "mcp_servers": [],
    }
    root = Path(plan["destination"])
    (root / "hub" / "src" / "agent_workflow_hub").mkdir(parents=True)
    (root / "packages" / "mcp").mkdir(parents=True)

    def run(argv, cwd):
        if "--runtime-probe" in argv:
            return json.dumps({
                "package": str(root / "hub" / "src" / "agent_workflow_hub" / "__init__.py"),
                "dependency": str(root / "packages" / "mcp" / "__init__.py"),
            })
        return ""

    monkeypatch.setattr(module, "_run", run)
    result = module.verify_runtime(plan, require_receipt=False)
    assert result["status"] == "verified"


def test_source_drift_rejected_before_release_creation(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment import runtime_bundle as module
    hub, request = fixture_request(tmp_path)
    plan = module.plan_runtime(hub, request, snapshot_composition(hub, request))
    (hub / "src/agent_workflow_hub/__init__.py").write_bytes(b"changed")
    with pytest.raises(module.RuntimeBundleError, match="source changed"):
        module.prepare_runtime(plan)
    assert not Path(request.runtime["destination"]).exists()


def test_runtime_only_retargets_hub_mcp_and_keeps_external_ini(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import effective_mcp_servers, runtime_python
    _, request = fixture_request(tmp_path)
    ini = str(tmp_path / "outside.ini")
    server = {"workflow": "primary-flow", "server_name": "fixture", "command": sys.executable,
              "args": ["-m", "agent_workflow_hub.cli", "jenkins-mcp", ini], "cwd": str(tmp_path)}
    other = {**server, "server_name": "third-party", "args": ["-m", "third_party"]}
    updated, unchanged = effective_mcp_servers(request, (server, other))
    assert updated["command"] == runtime_python(request.runtime)
    assert updated["args"] == ["-I", *server["args"]]
    assert updated["args"][-1] == ini
    assert unchanged == other


def test_system_runtime_retargets_hub_mcp_to_source_launcher(tmp_path):
    from agent_workflow_hub.specialized_agent_deployment.runtime_bundle import effective_mcp_servers
    _, request = runtime_request(tmp_path, {
        "mode": "system-source", "python": str(Path(sys._base_executable).resolve()),
        "wheelhouse": str(tmp_path / "wheels"),
        "destination": str(tmp_path / "system-release"),
    })
    ini = str(tmp_path / "outside.ini")
    server = {"workflow": "primary-flow", "server_name": "fixture", "command": sys.executable,
              "args": ["-m", "agent_workflow_hub.cli", "jenkins-mcp", ini], "cwd": str(tmp_path)}
    updated = effective_mcp_servers(request, (server,))[0]
    assert updated["command"] == request.runtime["python"]
    assert updated["args"] == ["-I", str(Path(request.runtime["destination"]) / "run-workflow-hub.py"),
                                "jenkins-mcp", ini]
    assert updated["cwd"] == str(Path(request.runtime["destination"]) / "hub")


def test_service_prepares_runtime_before_host_apply_and_stops_on_failure(tmp_path, monkeypatch):
    from dataclasses import replace
    from agent_workflow_hub.specialized_agent_deployment import service as module
    from agent_workflow_hub.specialized_agent_deployment.contracts import HostFacts, WriteIntent
    hub, request = fixture_request(tmp_path)
    events = []
    class Adapter:
        def discover(self, request):
            return HostFacts(host=request.host, compatibility="verified", version="fixture",
                             target_root=str(tmp_path / "host"), facts={})
        def plan_writes(self, request, snapshots, persona, facts):
            content = persona.encode()
            return (WriteIntent(target=str(tmp_path / "host/AGENTS.md"), action="create",
                content_sha256=hashlib.sha256(content).hexdigest(), size=len(content),
                description="fixture", parameters={"kind": "file", "payload_kind": "persona",
                "staging_relative": "host-files/AGENTS.md"}),)
        def apply(self, context):
            events.append("host apply")
    adapter = Adapter()
    service = module.DeploymentService(adapter_factory=lambda *args: adapter)
    request_path = hub / "request.json"
    request_path.write_text(json.dumps(request.to_mapping()), encoding="utf-8")
    manifest = service.preview(hub, request_path)
    def fail(plan):
        events.append("prepare")
        raise RuntimeError("fixture install failure")
    monkeypatch.setattr(module, "prepare_runtime", fail)
    manifest_path = hub / "workflows/specialized-agent-deployment/outputs/fixture/deployment-manifest.json"
    with pytest.raises(module.DeploymentServiceError, match="install failure"):
        service.apply(hub, manifest_path, manifest.plan_sha256)
    assert events == ["prepare"]
    assert not (tmp_path / "host").exists()


@pytest.mark.parametrize("mode", ["system-source", "isolated"])
def test_selected_release_requirement_survives_download_and_offline_plan(tmp_path, monkeypatch, mode):
    from agent_workflow_hub.specialized_agent_deployment import runtime_bundle as rb

    hub, request = runtime_request(tmp_path, {
        "mode": mode, "python": str(Path(sys._base_executable).resolve()),
        "wheelhouse": str(tmp_path / "wheels"), "destination": str(tmp_path / "release"),
        "requirements": ["lancedb>=0.37.1"],
    })
    commands = []
    monkeypatch.setattr(rb, "_run", lambda args, _cwd: commands.append(args))
    rb.prepare_wheelhouse(hub, Path(request.runtime["python"]), tmp_path / "new",
                          extra_requirements=request.runtime["requirements"])
    assert "lancedb>=0.37.1" in commands[0] and "--only-binary=:all:" in commands[0]
    assert request.to_mapping()["runtime"]["requirements"] == ["lancedb>=0.37.1"]
    plan = rb.plan_runtime(hub, request, snapshot_composition(hub, request))
    installs = [c for c in plan["commands"] if "lancedb>=0.37.1" in c]
    assert len(installs) == 1 and "--no-index" in installs[0]
    assert plan["requirements_selected"] == ["lancedb>=0.37.1"]
    assert "pypdf" not in plan["requirements"]
    data = request.to_mapping()
    data["runtime"]["requirements"] = ["lancedb>=0.38.0"]
    changed = DeploymentRequest.from_mapping(data)
    assert rb.plan_runtime(hub, changed, snapshot_composition(hub, changed))["sha256"] != plan["sha256"]


@pytest.mark.parametrize("values", [
    ["--index-url"], ["demo @ https://example.test/pkg.whl"], ["file:../private"],
    ["demo; os_name == 'nt'"], ["demo-pkg", "demo_pkg"], ["../local.whl"], ["local.whl"],
    ["demo\n--extra-index-url"], [None], "demo",
    ["demo===https://example.invalid/pkg"], ["demo==="], ["demo===/tmp/local"],
    ["file.tgz"], ["file.tar.bz2"],
])
def test_deployment_requirements_only_accept_plain_release_specs(values):
    from agent_workflow_hub.specialized_agent_deployment.contracts import runtime_requirements
    with pytest.raises(DeploymentContractError):
        runtime_requirements(values)


@pytest.mark.parametrize("line", [
    "-r sub.txt", "--find-links .", "local.whl", "demo>=1", "--index-url https://example.test",
    "demo @ https://example.test/demo.whl --hash=sha256:" + "1" * 64,
    "mcp==0.1 --hash=sha256:" + "a" * 64,
    "mcp==bogus --hash=sha256:" + "a" * 64,
    "# unverified-runtime-lock",
])
def test_unsafe_or_conflicting_locks_rejected_before_download_and_preview(tmp_path, monkeypatch, line):
    from agent_workflow_hub.specialized_agent_deployment import runtime_bundle as rb

    lock = tmp_path / "input.lock"
    lock.write_text(line, encoding="utf8")
    hub, request = runtime_request(tmp_path, {
        "mode": "system-source", "python": str(Path(sys._base_executable).resolve()),
        "wheelhouse": str(tmp_path / "wheels"), "destination": str(tmp_path / "release"),
        "requirement_locks": [str(lock)],
    })
    monkeypatch.setattr(rb, "_run", lambda *_: pytest.fail("unexpected download"))
    with pytest.raises(rb.RuntimeBundleError):
        rb.prepare_wheelhouse(hub, Path(request.runtime["python"]), tmp_path / "new", (lock,))
    assert not (tmp_path / "new").exists()
    with pytest.raises(rb.RuntimeBundleError):
        rb.plan_runtime(hub, request, snapshot_composition(hub, request))


def test_selected_release_checks_versions_in_deployed_packages(tmp_path, monkeypatch):
    from agent_workflow_hub.specialized_agent_deployment import runtime_bundle as rb

    probe = tmp_path / "hub/src/agent_workflow_hub/__init__.py"
    dep = tmp_path / "packages/mcp/__init__.py"
    plan = {"destination": str(tmp_path), "mode": "system-source", "python": sys.executable,
            "files": [], "sha256": "a" * 64, "requirements_selected": ["demo>=1.0"],
            "commands": [["pip", "install"], ["python", "--runtime-probe"]]}
    (tmp_path / "runtime-ready.json").write_text(json.dumps(
        {"sha256": plan["sha256"], "resolved_requirements": {"demo": "1.2"}}
    ), encoding="utf8")
    resolved = [["demo", "1.2"]]
    def run(args, cwd):
        if "--runtime-probe" in args:
            return json.dumps({"package": str(probe), "dependency": str(dep)})
        return json.dumps(resolved)
    monkeypatch.setattr(rb, "_run", run)
    assert rb.verify_runtime(plan)["resolved_requirements"] == {"demo": "1.2"}
    for values in ([], [["demo", "0.9"]], [["demo", "1.3"]], [["Demo", "1.1"], ["demo", "1.2"]]):
        resolved[:] = values
        with pytest.raises(rb.RuntimeBundleError):
            rb.verify_runtime(plan)

@pytest.mark.parametrize("mode", ["isolated", "system-source"])
def test_lock_constrains_download_and_install_without_relaxing_hashes(tmp_path, monkeypatch, mode):
    from agent_workflow_hub.specialized_agent_deployment import runtime_bundle as rb

    lock = tmp_path / "selected.lock"
    lock.write_text("mcp==1.1 --hash=sha256:" + "0" * 64 + "\n", encoding="utf8")
    hub, request = runtime_request(tmp_path, {
        "mode": mode, "python": str(Path(sys._base_executable).resolve()),
        "wheelhouse": str(tmp_path / "wheels"), "destination": str(tmp_path / "release"),
        "requirement_locks": [str(lock)],
    })
    downloads = []
    def record(args, _cwd):
        downloads.append(args)
        if "--constraint" in args:
            assert Path(args[args.index("--constraint") + 1]).read_bytes() == b"mcp==1.1\n"

    monkeypatch.setattr(rb, "_run", record)
    rb.prepare_wheelhouse(hub, Path(request.runtime["python"]), tmp_path / "new", (lock,))
    assert "--constraint" in downloads[0] and "--require-hashes" in downloads[1]
    plan = rb.plan_runtime(hub, request, snapshot_composition(hub, request))
    assert plan["locked_versions"] == {"mcp": "1.1"}
    constraints = next(f for f in plan["files"] if f["path"] == "runtime-requirements/constraints.txt")
    assert constraints["generated"] == "mcp==1.1\n"
    installs = [cmd for cmd in plan["commands"] if "install" in cmd]
    assert all("--constraint" in cmd for cmd in installs[:-1])
    assert "--require-hashes" in installs[-1] and "-r" in installs[-1]


def test_locked_package_is_checked_even_without_extra_requirements(tmp_path, monkeypatch):
    from agent_workflow_hub.specialized_agent_deployment import runtime_bundle as rb

    plan = {"destination": str(tmp_path), "mode": "system-source", "python": sys.executable,
            "files": [], "locked_versions": {"some-package": "1.2"},
            "commands": [["pip", "install"], ["python", "--runtime-probe"]]}
    resolved = [["some_package", "1.2"]]

    def run(args, cwd):
        if "--runtime-probe" in args:
            return json.dumps({"package": str(cwd / "hub/src/agent_workflow_hub/__init__.py"),
                               "dependency": str(cwd / "packages/mcp/__init__.py")})
        return json.dumps(resolved)

    monkeypatch.setattr(rb, "_run", run)
    result = rb.verify_runtime(plan, require_receipt=False)
    assert result["resolved_requirements"] == {"some-package": "1.2"}
    for values in ([], [["some-package", "1.3"]]):
        resolved[:] = values
        with pytest.raises(rb.RuntimeBundleError, match="locked dependency"):
            rb.verify_runtime(plan, require_receipt=False)
