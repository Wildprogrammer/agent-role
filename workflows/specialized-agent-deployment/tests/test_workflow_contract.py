from __future__ import annotations

import json
from pathlib import Path

from agent_workflow_hub.contracts import validate_skill
from agent_workflow_hub.frontmatter import parse_markdown


REPOSITORY_ROOT = Path(__file__).resolve().parents[3]
WORKFLOW_ROOT = REPOSITORY_ROOT / "workflows" / "specialized-agent-deployment"
SKILL_PATH = WORKFLOW_ROOT / "SKILL.md"
EXPECTED_ENTRYPOINTS = {
    "preview": (
        "python <HUB_ROOT>/workflows/specialized-agent-deployment/scripts/"
        "specialized_agent_deployment.py preview --hub-root <HUB_ROOT> "
        "--request <ABSOLUTE_JSON>"
    ),
    "apply": (
        "python <HUB_ROOT>/workflows/specialized-agent-deployment/scripts/"
        "specialized_agent_deployment.py apply --hub-root <HUB_ROOT> "
        "--manifest <ABSOLUTE_JSON> --confirmed-plan-sha256 <SHA256>"
    ),
    "verify": (
        "python <HUB_ROOT>/workflows/specialized-agent-deployment/scripts/"
        "specialized_agent_deployment.py verify --hub-root <HUB_ROOT> "
        "--manifest <ABSOLUTE_JSON>"
    ),
}


def test_workflow_declares_exact_contract() -> None:
    frontmatter, body = parse_markdown(SKILL_PATH)
    contract = validate_skill(SKILL_PATH, frontmatter, body)

    assert contract.name == "specialized-agent-deployment"
    assert contract.metadata["workflow-version"] == "0.10.0"
    assert json.loads(contract.metadata["required-capabilities"]) == []
    assert "roles" not in contract.metadata
    assert json.loads(contract.metadata["entrypoints"]) == EXPECTED_ENTRYPOINTS
    assert json.loads(contract.metadata["supported-hosts"]) == [
        "codex",
        "openclaw",
        "claude-code",
        "hermes",
        "opencode",
        "workbuddy",
    ]
    assert "Hermes Profile" in body
    assert "DeepSeek Harness Web 用户 Preset" in body


def test_skill_has_one_deployment_gate_and_no_extra_review() -> None:
    _, body = parse_markdown(SKILL_PATH)
    gate_section = body.split("## 人工确认", 1)[1].split("## ", 1)[0]
    assert gate_section.count("deployment_review") == 1
    assert "requirements_review" not in body
    assert "integration_review" not in body
    assert "普通澄清不是确认门" in body


def test_skill_keeps_composition_explicit_without_dependency_manifest() -> None:
    _, body = parse_markdown(SKILL_PATH)
    for required in (
        "完整读取主工作流",
        "语义识别",
        "显式传入",
        "不得新增依赖 YAML",
        "manifest 不是工作流依赖权威",
        "不得复制主流程步骤",
    ):
        assert required in body
    assert not list(WORKFLOW_ROOT.glob("*dependenc*.y*ml"))


def test_skill_preserves_easy_use_and_honest_verification() -> None:
    _, body = parse_markdown(SKILL_PATH)
    for required in (
        "澄清",
        "快照",
        "预览",
        "apply",
        "分层验证",
        "partially_verified",
        "不安装或修改宿主",
        "不自动删除",
        "不自动更新",
        "不提供 headless",
        "不创建 rule.md",
    ):
        assert required in body


def test_skill_defaults_to_system_python_without_global_package_mutation() -> None:
    _, body = parse_markdown(SKILL_PATH)
    for phrase in (
        "默认使用系统 Python",
        "system-source",
        "依赖冲突或需私有环境",
        "runtime.requirements",
        "无需为建环境单独确认",
        "不覆盖系统 Python",
        "不依赖开发目录",
        "不增加确认门",
    ):
        assert phrase in body
    reference = (WORKFLOW_ROOT / "references/standalone-runtime.md").read_text(encoding="utf-8")
    for phrase in ("system-source", "isolated", "packages/", "pip --target", "不安装、升级或卸载系统全局包"):
        assert phrase in reference


def test_request_schema_is_closed_and_limits_supported_hosts() -> None:
    schema_path = WORKFLOW_ROOT / "references" / "deployment-request.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    assert schema["additionalProperties"] is False
    assert schema["properties"]["host"]["enum"] == [
        "hermes",
        "deepseek-harness",
        "workbuddy",
    ]
    assert set(schema["required"]) == set(schema["properties"]) - {
        "runtime",
        "collaborators",
    }
    assert len(schema["properties"]["runtime"]["oneOf"]) == 2
    for runtime in schema["properties"]["runtime"]["oneOf"]:
        assert "requirement_locks" in runtime["properties"]
    enablement = schema["$defs"]["hermesEnablement"]
    assert enablement["additionalProperties"] is False
    assert set(enablement["required"]) == set(enablement["properties"])
    assert enablement["properties"]["mode"]["const"] == "full"
    assert enablement["properties"]["source_profile"]["const"] == "active"
    assert "minItems" not in enablement["properties"]["platforms"]
    assert schema["$defs"]["dshSchedule"]["required"] == ["enabled"]
    cron = schema["$defs"]["hermesCronJob"]
    assert set(cron["required"]) == {"id", "schedule", "prompt", "timezone"}
    assert cron["additionalProperties"] is False
    mcp = schema["$defs"]["dshMcpServer"]
    assert mcp["additionalProperties"] is False
    assert set(mcp["required"]) == {"workflow", "server_name", "command", "args", "cwd"}
    collaborator = schema["$defs"]["collaborator"]
    assert collaborator["additionalProperties"] is False
    assert collaborator["properties"]["transport"]["enum"] == [
        "hermes-bot-mode",
        "hermes-api-server",
    ]
    assert collaborator["properties"]["capability"]["const"] == "business-requirement-support"
    # api_server 可选字段默认不必填，且 key 只存变量名不存明文
    for optional in ("api_server_base_url", "api_server_key_env"):
        assert optional not in collaborator["required"]
        assert optional in collaborator["properties"]
    assert "127\\.0\\.0\\.1" in collaborator["properties"]["api_server_base_url"]["pattern"]
    assert collaborator["properties"]["api_server_key_env"]["pattern"].startswith("^[A-Za-z_")
    api_rule = collaborator["allOf"][0]
    assert api_rule["then"]["properties"]["local_role"]["const"] == "consumer"


def test_weixin_switch_schema_is_available_only_for_hermes() -> None:
    schema_path = WORKFLOW_ROOT / "references" / "deployment-request.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    host_options = {
        rule["if"]["properties"]["host"]["const"]: rule["then"]["properties"]["host_options"]
        for rule in schema["allOf"]
    }
    hermes_options = host_options["hermes"]
    assert host_options["workbuddy"]["maxProperties"] == 0
    assert hermes_options["properties"]["weixin_switch"] == {
        "$ref": "#/$defs/weixinSwitch"
    }
    switch = schema["$defs"]["weixinSwitch"]
    assert switch["additionalProperties"] is False
    assert switch["required"] == ["script_path"]
    assert set(switch["properties"]) == {"script_path"}
    dsh_options = host_options["deepseek-harness"]
    assert "weixin_switch" not in dsh_options["properties"]


def test_skill_owns_deployment_copy_specialization_without_mutating_templates() -> None:
    _, body = parse_markdown(SKILL_PATH)
    for phrase in (
        "collaborators",
        "只修改部署目标中的 Skill 副本",
        "不得修改通用源 Skill",
        "message_agent",
        "不增加确认门",
        "两条精确文件",
    ):
        assert phrase in body
    hermes = (WORKFLOW_ROOT / "references" / "hermes.md").read_text(encoding="utf-8")
    for phrase in ("Desktop Bot Mode", "platforms: []", "不新增外部平台路由"):
        assert phrase in hermes


def test_dsh_collaboration_requires_a_durable_child_without_a_new_user_gate() -> None:
    _, body = parse_markdown(SKILL_PATH)
    reference = (WORKFLOW_ROOT / "references" / "deepseek-harness.md").read_text(
        encoding="utf-8"
    )

    for phrase in (
        "ask_business_agent",
        "run_in_background",
        "持续子 Agent",
        "部署副本本地守卫",
        "send_message",
        "不增加确认门",
    ):
        assert phrase in body + "\n" + reference


def test_skill_treats_full_enablement_as_scope_not_an_extra_gate() -> None:
    _, body = parse_markdown(SKILL_PATH)
    for required in (
        "是否需要完整启用",
        "选择哪些消息平台",
        "能力范围澄清",
        "不是新增确认门",
        "单一 Gateway",
        "multiplex_profiles",
        "profile_routes",
        "外部资源只读",
        "readiness-only",
    ):
        assert required in body
    assert body.count("deployment_review") == 1


def test_host_references_define_bounded_behavior_verification() -> None:
    material = {
        path.name: path.read_text(encoding="utf-8")
        for path in (
            WORKFLOW_ROOT / "references" / "host-behavior-verification.md",
            WORKFLOW_ROOT / "references" / "hermes.md",
            WORKFLOW_ROOT / "references" / "deepseek-harness.md",
        )
    }
    assert "不执行业务任务" in material["host-behavior-verification.md"]
    assert "0.20.6" in material["hermes.md"]
    assert "gateway.multiplex_profiles" in material["hermes.md"]
    assert "gateway.profile_routes" in material["hermes.md"]
    assert "enabled: false" in material["hermes.md"]
    assert "不发送真实消息" in material["host-behavior-verification.md"]
    assert "0.1.2-alpha.2" in material["deepseek-harness.md"]
    assert "0.1.5-rc.2" in material["deepseek-harness.md"]
    assert "profiles/node_modules/@deepseek-ai" in material["deepseek-harness.md"]
    assert "prefix" in material["deepseek-harness.md"]
    assert "compatible_not_runnable" in material["deepseek-harness.md"]
    assert "partially_verified" in material["deepseek-harness.md"]
