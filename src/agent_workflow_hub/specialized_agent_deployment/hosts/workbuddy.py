"""Deploy a fixed-snapshot task skill into a local WorkBuddy workspace."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from ..contracts import (
    DeploymentRequest,
    HostFacts,
    SkillSelection,
    SkillSnapshot,
    VerificationResult,
    WriteIntent,
)
from ..filesystem import (
    MANAGED_MARKER,
    ManagedTargetError,
    ManagedWrite,
    TransactionOutcomeUnknown,
    _stable_bytes,
    _validate_path,
    apply_managed_transaction,
    validate_managed_target,
)
from ..sources import snapshot_skill
from .base import (
    ApplyContext,
    FinalizeContext,
    HostApplyResult,
    VerifyContext,
    guidance_host_facts,
)


def _target(request: DeploymentRequest) -> Path:
    return Path(request.workdir) / ".workbuddy" / "skills" / request.agent_id


def _identity(request: DeploymentRequest) -> dict[str, str]:
    return {
        "schema_version": request.schema_version,
        "deployment_id": request.deployment_id,
        "agent_id": request.agent_id,
        "host": request.host,
    }


def _sha(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def _files(snapshots: tuple[SkillSnapshot, ...], persona_sha: str) -> dict[str, str]:
    return {
        "SKILL.md": persona_sha,
        **{
            f"references/skills/{snapshot.selection.name}/{record.relative_path}": record.sha256
            for snapshot in snapshots
            for record in snapshot.files
        },
    }


def workbuddy_marker(
    request: DeploymentRequest, snapshots: tuple[SkillSnapshot, ...], persona_sha: str
) -> bytes:
    return json.dumps(
        {**_identity(request), "files": _files(snapshots, persona_sha)},
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")


class WorkBuddyAdapter:
    kind = "workbuddy"

    def __init__(self, staging_root: Path) -> None:
        self._receipt = staging_root / "workbuddy-applied-marker.json"

    def discover(self, request: DeploymentRequest) -> HostFacts:
        target = _target(request)
        _validate_path(target, "WorkBuddy skill directory")
        workdir = Path(request.workdir).resolve()
        if workdir in {Path.home().resolve(), Path(workdir.anchor)}:
            raise ManagedTargetError("WorkBuddy requires a project workspace, not a global root")
        if not workdir.is_dir():
            return guidance_host_facts(
                host="workbuddy",
                compatibility="compatible_not_runnable",
                version=None,
                target_root=target,
                guidance=("先准备一个本地目录，并在 WorkBuddy 中将它选为任务工作目录。",),
            )
        if len(request.agent_id) > 64:
            raise ManagedTargetError("WorkBuddy skill name must have at most 64 characters")
        validate_managed_target(target, mode=request.mode, expected_marker=_identity(request))
        return HostFacts(
            host="workbuddy",
            compatibility="conditional",
            version=None,
            target_root=str(target),
            facts={
                "registration": "project-native",
                "guidance": [
                    "在 WorkBuddy 本地任务中选择请求里的 workdir，并从技能选择器调用该 Agent ID。"
                ],
            },
        )

    def plan_writes(
        self,
        request: DeploymentRequest,
        snapshots: tuple[SkillSnapshot, ...],
        persona: str,
        facts: HostFacts,
    ) -> tuple[WriteIntent, ...]:
        if facts.compatibility != "conditional":
            return ()

        if any(Path(item.relative_path).name.casefold() == ".env"
               for snapshot in snapshots for item in snapshot.files):
            raise ManagedTargetError("private .env is not a deployable Skill resource; use an external config reference")
        target = _target(request)
        marker = target / MANAGED_MARKER
        persona_bytes = persona.encode("utf-8")
        persona_sha = _sha(persona_bytes)
        marker_bytes = workbuddy_marker(request, snapshots, persona_sha)
        previous: dict[str, str] = {}
        marker_before = None
        _validate_path(self._receipt, "WorkBuddy deployment receipt")
        if request.mode == "update":
            old_marker = _stable_bytes(marker)
            if _stable_bytes(self._receipt) != old_marker:
                raise ManagedTargetError("WorkBuddy marker differs from the Hub deployment receipt")
            previous = _managed_hashes(request, old_marker)
            marker_before = _sha(old_marker)
        elif self._receipt.exists():
            raise ManagedTargetError("WorkBuddy deployment_id already has a Hub receipt")

        desired = _files(snapshots, persona_sha)
        if set(previous) - desired.keys():
            raise ManagedTargetError(
                "WorkBuddy update would leave removed snapshot files; deploy under a new agent_id"
            )
        if previous:
            for snapshot in snapshots:
                name = snapshot.selection.name
                prefix = f"references/skills/{name}/"
                expected_paths = {path.removeprefix(prefix) for path in previous if path.startswith(prefix)}
                path = target / "references" / "skills" / name
                if expected_paths or path.exists() or path.is_symlink():
                    actual = _deployed_snapshot(target, name)
                    if {record.relative_path for record in actual.files} != expected_paths:
                        raise ManagedTargetError(f"WorkBuddy snapshot contains unmanaged files: {path}")
        for relative in desired:
            path = target / relative
            _validate_path(path, "WorkBuddy managed file")
            if relative in previous:
                if _sha(_stable_bytes(path)) != previous[relative]:
                    raise ManagedTargetError(f"WorkBuddy managed file changed: {path}")
            elif path.exists() or path.is_symlink():
                raise ManagedTargetError(f"WorkBuddy file is not owned by this deployment: {path}")

        def intent(relative: str, digest: str, size: int, staging: str, kind: str, before: str | None) -> WriteIntent:
            return WriteIntent(
                target=str(target / relative),
                action="create" if before is None else "update",
                content_sha256=digest,
                size=size,
                expected_before_sha256=before,
                description=f"WorkBuddy {kind}",
                parameters={"kind": "file", "staging_relative": f"host-files/{staging}", "payload_kind": kind},
            )

        writes = []
        for snapshot in snapshots:
            for record in snapshot.files:
                staging = f"skills/{snapshot.selection.name}/{record.relative_path}"
                relative = f"references/{staging}"
                writes.append(
                    intent(relative, record.sha256, record.size, staging, "skill", previous.get(relative))
                )
        writes.append(intent(MANAGED_MARKER, _sha(marker_bytes), len(marker_bytes), MANAGED_MARKER, "marker", marker_before))
        # WorkBuddy can discover the activation file as soon as it is written.
        writes.append(intent("SKILL.md", persona_sha, len(persona_bytes), "SKILL.md", "persona", previous.get("SKILL.md")))
        return tuple(writes)

    def apply(self, context: ApplyContext) -> HostApplyResult:
        request = context.plan.request
        validate_managed_target(_target(request), mode=request.mode, expected_marker=_identity(request))
        writes = []
        for intent in context.plan.writes:
            if intent.action == "command":
                continue  # The service prepares and verifies the optional runtime.
            staged = context.staging_root / intent.parameters["staging_relative"]
            _validate_path(staged, "WorkBuddy staged file")
            content = _stable_bytes(staged)
            if _sha(content) != intent.content_sha256:
                raise ManagedTargetError(f"WorkBuddy staged digest changed: {staged}")
            writes.append(
                ManagedWrite(
                    target=Path(intent.target),
                    content=content,
                    expected_before_sha256=intent.expected_before_sha256,
                )
            )
        marker = next(write for write in writes if write.target.name == MANAGED_MARKER
                      and write.target.parent == _target(request))
        receipt = ManagedWrite(
            target=self._receipt,
            content=marker.content,
            expected_before_sha256=marker.expected_before_sha256,
        )
        target = _target(request)
        if request.mode == "create":
            target.mkdir(parents=True)
            owner = target.stat()
        else:
            owner = None
        try:
            apply_managed_transaction((*writes, receipt), backup_root=context.backup_root)
        except TransactionOutcomeUnknown:
            raise
        except Exception:
            if owner is not None:
                self._remove_empty_create_tree(target, writes, owner)
            raise
        return HostApplyResult(
            status="applied",
            managed_paths=tuple(write.target for write in writes),
            details={},
        )

    @staticmethod
    def _remove_empty_create_tree(target: Path, writes: list[ManagedWrite], owner: os.stat_result) -> None:
        directories = {
            parent for write in writes for parent in write.target.parents
            if parent == target or parent.is_relative_to(target)
        }
        try:
            _validate_path(target, "WorkBuddy rollback directory")
            current = target.stat()
            if (current.st_dev, current.st_ino) != (owner.st_dev, owner.st_ino):
                return
            for directory in sorted(directories, key=lambda path: len(path.parts), reverse=True):
                _validate_path(directory, "WorkBuddy rollback directory")
                if directory.is_dir():
                    directory.rmdir()
        except (OSError, ManagedTargetError):
            return  # Leave any nonempty or moved directory to be reconciled.

    def verify(self, context: VerifyContext) -> VerificationResult:
        request = context.manifest.request
        target = _target(request)
        try:
            validate_managed_target(target, mode="update", expected_marker=_identity(request))
            marker_path = target / MANAGED_MARKER
            marker = _stable_bytes(marker_path)
            if _sha(marker) != context.manifest.host_facts.facts.get("managed_marker_sha256"):
                raise ManagedTargetError("WorkBuddy marker differs from the confirmed manifest")
            _validate_path(self._receipt, "WorkBuddy deployment receipt")
            if _stable_bytes(self._receipt) != marker:
                raise ManagedTargetError("WorkBuddy marker differs from the Hub deployment receipt")
            files = _managed_hashes(request, marker)
            if {target / name for name in files} | {marker_path} != set(map(Path, context.manifest.managed_paths)):
                raise ManagedTargetError("WorkBuddy marker and deployment manifest paths differ")
            for relative, expected in files.items():
                path = target / relative
                _validate_path(path, "WorkBuddy managed file")
                if _sha(_stable_bytes(path)) != expected:
                    raise ManagedTargetError(f"WorkBuddy managed file changed: {path}")
            for name, expected in context.manifest.skill_tree_sha256s.items():
                if _deployed_snapshot(target, name).tree_sha256 != expected:
                    raise ManagedTargetError(f"WorkBuddy snapshot changed: {name}")
        except (OSError, ValueError, RuntimeError) as exc:
            return VerificationResult(
                schema_version=request.schema_version,
                deployment_id=request.deployment_id,
                status="failed",
                static={"status": "failed"},
                discovery={"status": "not_run"},
                behavior={"status": "not_run"},
                details=(str(exc),),
            )
        return VerificationResult(
            schema_version=request.schema_version,
            deployment_id=request.deployment_id,
            status="partially_verified",
            static={"status": "verified", "activation_skill": str(target / "SKILL.md")},
            discovery={"status": "not_run"},
            behavior={"status": "not_run"},
            details=("在 WorkBuddy 选择目标本地目录并调用该技能，核对主工作流加载与 Agent 身份。",),
        )

    def finalize(self, context: FinalizeContext) -> VerificationResult:
        return context.verification


def _managed_hashes(request: DeploymentRequest, marker_bytes: bytes) -> dict[str, str]:
    value = json.loads(marker_bytes)
    if not isinstance(value, dict) or any(value.get(key) != item for key, item in _identity(request).items()):
        raise ManagedTargetError("WorkBuddy marker identity changed")
    files = value.get("files")
    if not isinstance(files, dict) or "SKILL.md" not in files:
        raise ManagedTargetError("WorkBuddy marker lacks its managed file hashes")
    for name, digest in files.items():
        if (
            (name != "SKILL.md" and not name.startswith("references/skills/"))
            or any(part in {"", ".", ".."} or ":" in part for part in name.split("/"))
            or "\\" in name
            or not isinstance(digest, str)
            or len(digest) != 64
            or any(character not in "0123456789abcdef" for character in digest)
        ):
            raise ManagedTargetError("invalid WorkBuddy marker file record")
    return files



def _deployed_snapshot(target: Path, name: str) -> SkillSnapshot:
    selection = SkillSelection(
        name=name, source_kind="external-skill",
        source=str(target / "references" / "skills" / name),
        reason="read deployed WorkBuddy snapshot",
    )
    return snapshot_skill(target, selection)
