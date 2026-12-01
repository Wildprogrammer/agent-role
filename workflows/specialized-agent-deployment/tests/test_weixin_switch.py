from __future__ import annotations

from pathlib import Path

import pytest

from agent_workflow_hub.specialized_agent_deployment.contracts import DeploymentRequest
from agent_workflow_hub.specialized_agent_deployment import weixin_switch


def request(tmp_path: Path, *, switch: object | None) -> DeploymentRequest:
    host_options = {} if switch is None else {"weixin_switch": switch}
    return DeploymentRequest.from_mapping(
        {
            "schema_version": "1.0",
            "deployment_id": "weixin-switch-fixture",
            "agent_id": "fixture-agent",
            "display_name": "Fixture Agent",
            "purpose": "verify optional Hermes switch support",
            "host": "hermes",
            "mode": "create",
            "primary_workflow": "daily-assistant",
            "related_workflows": [],
            "auxiliary_skills": [],
            "workdir": str((tmp_path / "workdir").resolve()),
            "config_refs": [],
            "host_options": host_options,
        }
    )


def test_parse_absent_switch_preserves_legacy_request(tmp_path: Path) -> None:
    assert weixin_switch.parse_weixin_switch_request(request(tmp_path, switch=None)) is None


def test_parse_switch_accepts_only_one_absolute_script_path(tmp_path: Path) -> None:
    script = (tmp_path / "weixin_profile_switch.py").resolve()

    spec = weixin_switch.parse_weixin_switch_request(
        request(tmp_path, switch={"script_path": str(script)})
    )

    assert spec == weixin_switch.WeixinSwitchSpec(script_path=str(script))
    assert spec.to_mapping() == {"script_path": str(script)}

    with pytest.raises(weixin_switch.WeixinSwitchError, match="unknown"):
        weixin_switch.parse_weixin_switch_request(
            request(
                tmp_path,
                switch={"script_path": str(script), "route_name": "unstable-label"},
            )
        )


def test_render_switch_block_uses_exact_confirmed_command_protocol(tmp_path: Path) -> None:
    script = (tmp_path / "weixin_profile_switch.py").resolve()
    spec = weixin_switch.WeixinSwitchSpec(script_path=str(script))

    first = weixin_switch.render_weixin_switch_block(spec, newline="\n")
    second = weixin_switch.render_weixin_switch_block(spec, newline="\n")
    text = first.decode("utf-8")

    assert first == second
    assert text.count(weixin_switch.MARKER_START) == 1
    assert text.count(weixin_switch.MARKER_END) == 1
    assert "/agent <profile名>" in text
    assert f'python "{script}" list' in text
    assert f'python "{script}" switch --profile <目标> --yes' in text
    assert "确认切换到 <目标>？" in text
    assert "确认仅在当前会话内、且仅对本次目标有效" in text
    assert "微信离线约 30 秒" in text
    assert "不重试" in text
    assert "--route-name" not in text


def test_replace_or_append_keeps_exactly_one_managed_block(tmp_path: Path) -> None:
    script = (tmp_path / "weixin_profile_switch.py").resolve()
    block = weixin_switch.render_weixin_switch_block(
        weixin_switch.WeixinSwitchSpec(script_path=str(script)),
        newline="\n",
    )

    first = weixin_switch.replace_or_append_block(b"# Persona\n", block)
    second = weixin_switch.replace_or_append_block(first, block)

    assert second == first
    assert second.count(weixin_switch.MARKER_START.encode("utf-8")) == 1
    assert second.count(weixin_switch.MARKER_END.encode("utf-8")) == 1
