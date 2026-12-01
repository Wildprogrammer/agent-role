"""Weixin DM hot-switch collaboration block rendering.

Renders the persona block that teaches a deployed profile to honor the
``/agent <profile>`` DM command: two-step confirmed switching of the weixin DM
profile route via the shared host script. The block is idempotent and is
written into the target profile's SOUL.md between managed markers.
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from .contracts import DeploymentRequest

MARKER_START = "<!-- agent-workflow-hub:weixin-switch:start -->"
MARKER_END = "<!-- agent-workflow-hub:weixin-switch:end -->"


class WeixinSwitchError(ValueError):
    """Raised when the optional Hermes switch provider is invalid."""


@dataclass(frozen=True, kw_only=True)
class WeixinSwitchSpec:
    """One host-scoped provider implementing the Weixin switch CLI protocol."""

    script_path: str

    def __post_init__(self) -> None:
        if (
            type(self.script_path) is not str
            or not self.script_path.strip()
            or any(char in self.script_path for char in "\r\n")
            or not Path(self.script_path).is_absolute()
        ):
            raise WeixinSwitchError("script_path must be a nonblank absolute path")
        object.__setattr__(self, "script_path", str(Path(self.script_path)))

    def to_mapping(self) -> dict[str, object]:
        return {"script_path": self.script_path}


def parse_weixin_switch_request(request: DeploymentRequest) -> WeixinSwitchSpec | None:
    """Parse the closed Hermes host option; absence preserves legacy behavior."""

    if "weixin_switch" not in request.host_options:
        return None
    raw = request.host_options["weixin_switch"]
    if request.host != "hermes":
        raise WeixinSwitchError("weixin_switch requires the Hermes host")
    if not isinstance(raw, Mapping):
        raise WeixinSwitchError("host_options.weixin_switch must be an object")
    if set(raw) != {"script_path"}:
        raise WeixinSwitchError("weixin_switch fields are incomplete or unknown")
    return WeixinSwitchSpec(script_path=cast(str, raw["script_path"]))


def render_weixin_switch_block(
    spec: WeixinSwitchSpec,
    *,
    newline: str = "\n",
) -> bytes:
    """Persona block bytes for the weixin hot-switch command protocol."""
    if type(spec) is not WeixinSwitchSpec:
        raise WeixinSwitchError("rendering requires a WeixinSwitchSpec")
    if newline not in {"\n", "\r\n"}:
        raise WeixinSwitchError("newline must be LF or CRLF")
    body = (
        "## 微信 DM 热切换协议\n"
        "\n"
        "当前 Agent 只在用户消息严格匹配 `/agent <profile名>` 时处理微信 DM Profile 热切换；"
        "其它自然语言或一般聊天不得触发。收到指令后：\n"
        "\n"
        "1. 先跑 `python \"{script}\" list` 校验目标存在且不同于当前路由目标；目标为空或非法时只回复列表，"
        "不执行任何修改。\n"
        "2. 回复用户：`确认切换到 <目标>？切换期间微信离线约 30 秒，回复「确认」继续。`"
        "确认仅在当前会话内、且仅对本次目标有效；用户明确回复「确认」后，才执行 "
        "`python \"{script}\" switch --profile <目标> --yes`。用户换目标、换话题或隔多轮后必须重新从第 1 步开始。\n"
        "3. 脚本输出 `OK:` 时报告成功；输出 `ERROR:` 时如实报告。gateway 重启可能结束当前会话，"
        "这是预期现象；无论结果未知还是失败都不重试 switch，也不自行修改配置。\n"
        "\n"
        "边界：不做静默切换，不跳过确认，不使用历史确认，不执行未经用户确认的 rollback。"
    ).format(script=spec.script_path)
    text = f"{MARKER_START}\n{body}\n{MARKER_END}"
    return text.replace("\n", newline).encode("utf-8")


def replace_or_append_block(original: bytes, block: bytes) -> bytes:
    """Insert or replace the managed block in an existing persona payload, idempotently."""
    start = MARKER_START.encode("utf-8")
    end_marker = MARKER_END.encode("utf-8")
    i = original.find(start)
    if i >= 0:
        j = original.find(end_marker, i)
        if j >= 0:
            j += len(end_marker)
            # consume a trailing newline after the end marker if present
            if original[j : j + 2] == b"\r\n":
                j += 2
            elif original[j : j + 1] == b"\n":
                j += 1
            return original[:i] + block.rstrip(b"\r\n") + b"\n" + original[j:]
        raise ValueError("start marker present without end marker; refusing to touch")
    return original.rstrip(b"\r\n") + b"\n\n" + block.rstrip(b"\r\n") + b"\n"


__all__ = [
    "MARKER_END",
    "MARKER_START",
    "WeixinSwitchError",
    "WeixinSwitchSpec",
    "parse_weixin_switch_request",
    "render_weixin_switch_block",
    "replace_or_append_block",
]
