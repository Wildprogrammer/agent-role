"""Read-only planning for Agent setup. A plan is not consent or an installer."""

from __future__ import annotations

from importlib import import_module

from packaging.specifiers import SpecifierSet

from .contracts import INSTALLATION_SCOPES

LOCAL_ACTIONS = frozenset({"package", "venv", "cli", "clone"})
HIGH_IMPACT = frozenset({
    "shared-change", "desktop", "browser-engine", "model", "driver", "service", "host-config",
    "system-config", "elevate", "uninstall", "delete",
})
ACTIONS = LOCAL_ACTIONS | HIGH_IMPACT | {"detect", "reuse"}


def plan_installation(scope: str, action: str, *, changes_shared: bool = False) -> dict[str, object]:
    """Classify the actual destination and effect, independent of package manager.

    Caller must verify provenance/integrity before writing and match any prior
    authorization to the concrete target. No consent flag is read from a Skill.
    """
    if scope not in INSTALLATION_SCOPES or action not in ACTIONS:
        raise ValueError("unknown installation scope or action")
    if action in {"detect", "reuse"}:
        if changes_shared:
            raise ValueError("read-only operations cannot modify a shared environment")
        decision = "read-only"
    elif changes_shared or scope in {"global-runtime", "system"} or action in HIGH_IMPACT:
        decision = "explicit-authorization"
    else:
        decision = "automatic"
    return {"scope": scope, "action": action, "changes_shared": changes_shared, "decision": decision}


def compatible_import(name: str, requirement: str) -> str | None:
    """Verify the actually loaded package, including binary dependencies."""
    try:
        module = import_module(name)
        version = getattr(module, "__version__", None)
        if isinstance(version, str) and SpecifierSet(requirement).contains(version):
            return version
    except (ImportError, OSError, RuntimeError, AttributeError, ValueError):
        pass
    return None
