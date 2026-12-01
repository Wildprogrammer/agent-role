"""Closed, idempotent Hermes Cron deployment option."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from ..contracts import DeploymentRequest


_ID_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")


class HermesCronError(RuntimeError):
    """Raised when managed Cron state is ambiguous or invalid."""


@dataclass(frozen=True, kw_only=True)
class HermesCronSpec:
    id: str
    schedule: str
    prompt: str
    timezone: str
    deliver: str = "local"
    failure_deliver: str | None = None
    catch_up: bool = False
    skills: tuple[str, ...] = ()
    continuity: bool = False
    paused: bool = False

    def managed_name(self, deployment_id: str) -> str:
        return f"agent-workflow-hub-{deployment_id}-{self.id}"


def parse_cron_specs(request: DeploymentRequest) -> tuple[HermesCronSpec, ...]:
    raw = request.host_options.get("cron_jobs")
    if raw is None:
        return ()
    if type(raw) not in (list, tuple):
        raise HermesCronError("host_options.cron_jobs must be an array")
    allowed = {
        "id", "schedule", "prompt", "timezone", "deliver", "failure_deliver",
        "catch_up", "skills", "continuity", "paused",
    }
    specs: list[HermesCronSpec] = []
    for item in cast(list[object] | tuple[object, ...], raw):
        if not isinstance(item, Mapping) or set(item) - allowed:
            raise HermesCronError("Hermes cron job contains unknown fields")
        if not {"id", "schedule", "prompt", "timezone"} <= set(item):
            raise HermesCronError("Hermes cron job requires id, schedule, prompt, timezone")
        identifier = item.get("id")
        text_fields = (item.get("schedule"), item.get("prompt"), item.get("timezone"))
        if type(identifier) is not str or _ID_RE.fullmatch(identifier) is None:
            raise HermesCronError("Hermes cron id must be kebab-case")
        if not all(type(value) is str and value.strip() for value in text_fields):
            raise HermesCronError("Hermes cron schedule, prompt and timezone must be nonblank")
        skills_raw = item.get("skills", [])
        if type(skills_raw) not in (list, tuple) or not all(
            type(value) is str and _ID_RE.fullmatch(value) is not None
            for value in skills_raw
        ):
            raise HermesCronError("Hermes cron skills must be kebab-case strings")
        bool_fields = ("catch_up", "continuity", "paused")
        if any(field in item and type(item[field]) is not bool for field in bool_fields):
            raise HermesCronError("Hermes cron boolean fields must be booleans")
        deliver = item.get("deliver", "local")
        failure_deliver = item.get("failure_deliver")
        if type(deliver) is not str or not deliver.strip():
            raise HermesCronError("Hermes cron deliver must be nonblank")
        if failure_deliver is not None and (
            type(failure_deliver) is not str or not failure_deliver.strip()
        ):
            raise HermesCronError("Hermes cron failure_deliver must be nonblank or absent")
        specs.append(
            HermesCronSpec(
                id=identifier,
                schedule=cast(str, item["schedule"]),
                prompt=cast(str, item["prompt"]),
                timezone=cast(str, item["timezone"]),
                deliver=cast(str, deliver),
                failure_deliver=cast(str | None, failure_deliver),
                catch_up=cast(bool, item.get("catch_up", False)),
                skills=tuple(cast(list[str] | tuple[str, ...], skills_raw)),
                continuity=cast(bool, item.get("continuity", False)),
                paused=cast(bool, item.get("paused", False)),
            )
        )
    if len({item.id for item in specs}) != len(specs):
        raise HermesCronError("Hermes cron ids must be unique")
    return tuple(sorted(specs, key=lambda item: item.id.encode("utf-8")))


def read_cron_jobs(path: Path) -> tuple[dict[str, object], ...]:
    if not path.is_file():
        return ()
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError):
        raise HermesCronError(f"invalid Hermes Cron store: {path}") from None
    jobs = document.get("jobs") if type(document) is dict else None
    if type(jobs) is not list or not all(type(item) is dict for item in jobs):
        raise HermesCronError(f"invalid Hermes Cron job list: {path}")
    return tuple(cast(list[dict[str, object]], jobs))


def managed_cron_facts(
    request: DeploymentRequest,
    specs: tuple[HermesCronSpec, ...],
    jobs_path: Path,
) -> tuple[dict[str, object], ...]:
    jobs = read_cron_jobs(jobs_path)
    facts: list[dict[str, object]] = []
    for spec in specs:
        name = spec.managed_name(request.deployment_id)
        matches = [job for job in jobs if job.get("name") == name]
        if len(matches) > 1:
            raise HermesCronError(f"duplicate managed Hermes Cron name: {name}")
        job = matches[0] if matches else None
        facts.append(
            {
                "id": spec.id,
                "managed_name": name,
                "existing_job_id": job.get("id") if job else None,
                "existing_enabled": job.get("enabled") if job else None,
                "existing_sha256": _job_projection_sha256(job) if job else None,
            }
        )
    return tuple(facts)


def _job_projection(job: Mapping[str, object]) -> dict[str, object]:
    return {
        "name": job.get("name"),
        "schedule": job.get("schedule_display"),
        "prompt": job.get("prompt"),
        "timezone": job.get("timezone"),
        "deliver": job.get("deliver", "local"),
        "failure_deliver": job.get("failure_deliver"),
        "catch_up": bool(job.get("catch_up", False)),
        "skills": list(job.get("skills") or []),
        "continuity": bool(job.get("continuity", False)),
        "paused": job.get("enabled") is False,
    }


def _job_projection_sha256(job: Mapping[str, object]) -> str:
    import hashlib

    payload = json.dumps(
        _job_projection(job), sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def expected_projection(
    request: DeploymentRequest, spec: HermesCronSpec
) -> dict[str, object]:
    return {
        "name": spec.managed_name(request.deployment_id),
        "schedule": spec.schedule,
        "prompt": spec.prompt,
        "timezone": spec.timezone,
        "deliver": spec.deliver,
        "failure_deliver": spec.failure_deliver,
        "catch_up": spec.catch_up,
        "skills": list(spec.skills),
        "continuity": spec.continuity,
        "paused": spec.paused,
    }


def cron_argv(
    request: DeploymentRequest,
    spec: HermesCronSpec,
    *,
    existing_job_id: str | None,
) -> tuple[str, ...]:
    command = ["hermes", "--profile", request.agent_id, "cron"]
    if existing_job_id:
        command.extend(
            ("edit", existing_job_id, "--schedule", spec.schedule, "--prompt", spec.prompt)
        )
    else:
        command.extend(("create", spec.schedule, spec.prompt))
    command.extend(("--name", spec.managed_name(request.deployment_id)))
    command.extend(("--deliver", spec.deliver))
    if spec.failure_deliver is not None:
        command.extend(("--failure-deliver", spec.failure_deliver))
    elif existing_job_id:
        command.extend(("--failure-deliver", ""))
    command.extend(("--catch-up", "on" if spec.catch_up else "off"))
    command.extend(("--workdir", request.workdir, "--timezone", spec.timezone))
    if existing_job_id:
        if spec.skills:
            for skill in spec.skills:
                command.extend(("--skill", skill))
        else:
            command.append("--clear-skills")
        command.append("--continuity" if spec.continuity else "--no-continuity")
    else:
        for skill in spec.skills:
            command.extend(("--skill", skill))
        if spec.continuity:
            command.append("--continuity")
        if spec.paused:
            command.extend(("--paused", "--paused-reason", "managed deployment preview"))
    return tuple(command)


def pause_resume_argv(
    request: DeploymentRequest,
    spec: HermesCronSpec,
    *,
    existing_job_id: str | None,
    existing_enabled: object,
) -> tuple[str, ...] | None:
    if not existing_job_id or type(existing_enabled) is not bool:
        return None
    if spec.paused and existing_enabled:
        return ("hermes", "--profile", request.agent_id, "cron", "pause", existing_job_id)
    if not spec.paused and not existing_enabled:
        return ("hermes", "--profile", request.agent_id, "cron", "resume", existing_job_id)
    return None


def verify_cron_jobs(
    request: DeploymentRequest,
    specs: tuple[HermesCronSpec, ...],
    jobs_path: Path,
) -> bool:
    jobs = read_cron_jobs(jobs_path)
    for spec in specs:
        name = spec.managed_name(request.deployment_id)
        matches = [job for job in jobs if job.get("name") == name]
        if len(matches) != 1 or _job_projection(matches[0]) != expected_projection(request, spec):
            return False
    return True


__all__ = [
    "HermesCronError",
    "HermesCronSpec",
    "cron_argv",
    "managed_cron_facts",
    "parse_cron_specs",
    "pause_resume_argv",
    "read_cron_jobs",
    "verify_cron_jobs",
]
