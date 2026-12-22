import json

import pytest

from agent_workflow_hub.cli import main
from agent_workflow_hub.installation import HIGH_IMPACT, LOCAL_ACTIONS, plan_installation


@pytest.mark.parametrize("action", sorted(LOCAL_ACTIONS))
def test_local_setup_cannot_authorize_shared_or_system_changes(action):
    assert plan_installation("workspace-workflow", action)["decision"] == "automatic"
    assert plan_installation("workspace-shared", action)["decision"] == "automatic"
    for scope in ("global-runtime", "system"):
        assert plan_installation(scope, action)["decision"] == "explicit-authorization"
    assert plan_installation(
        "workspace-workflow", action, changes_shared=True
    )["decision"] == "explicit-authorization"


@pytest.mark.parametrize("action", sorted(HIGH_IMPACT))
def test_private_path_cannot_lower_impact(action):
    assert plan_installation("workspace-workflow", action)["decision"] == "explicit-authorization"


def test_planner_never_performs_an_install(capsys):
    assert main(["install-plan", "--action", "reuse", "--scope", "system"]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "read-only"
    args = ["install-plan", "--action", "cli", "--scope", "workspace-shared"]
    assert main(args) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "automatic"
    assert main([*args, "--changes-shared"]) == 0
    assert json.loads(capsys.readouterr().out)["decision"] == "explicit-authorization"
    assert main(["install-plan", "--action", "detect", "--scope", "system", "--changes-shared"]) == 2
    with pytest.raises(ValueError):
        plan_installation("unknown", "package")


def test_import_checks_loaded_version_and_broken_binary(monkeypatch):
    from types import SimpleNamespace
    from agent_workflow_hub import installation

    for version, expected in (("1.2.2", None), ("1.2.4", "1.2.4"), ("invalid", None)):
        monkeypatch.setattr(installation, "import_module", lambda _: SimpleNamespace(__version__=version))
        assert installation.compatible_import("example", ">=1.2.3") == expected

    def broken(name):
        raise ImportError("native dependency missing")

    monkeypatch.setattr(installation, "import_module", broken)
    assert installation.compatible_import("example", ">=1.2.3") is None
