"""Shared Linux provider detection and warning helpers."""

from __future__ import annotations

import shutil
import sys
from typing import TYPE_CHECKING, Callable, Mapping, Optional, Sequence

if TYPE_CHECKING:
    from src.config.schema import ActionConfig

_WARNED_MESSAGES: set[str] = set()


def warn_once(key: str, message: str) -> None:
    """Logs a one-time warning message to stderr keyed by `key`."""
    if key in _WARNED_MESSAGES:
        return
    _WARNED_MESSAGES.add(key)
    print(f"Warning: {message}", file=sys.stderr)


def get_provider_preference(
    action_cfg: Optional[ActionConfig],
    category: str,
    default: str = "auto",
) -> str:
    """Reads an optional provider override from `action_cfg.providers`."""
    if action_cfg is None:
        return default
    raw = action_cfg.providers.get(category, default)
    normalized = str(raw).strip().lower()
    return normalized or default


def resolve_cli_provider(
    preference: str,
    candidates: Sequence[str],
    *,
    category: str,
    which: Optional[Callable[[str], Optional[str]]] = None,
    aliases: Optional[Mapping[str, Sequence[str]]] = None,
) -> Optional[str]:
    """Resolves a CLI tool provider from an explicit preference or PATH auto-detection."""
    lookup = which or shutil.which
    normalized = preference.strip().lower() or "auto"
    alias_map = aliases or {}

    if normalized == "auto":
        for candidate in candidates:
            if lookup(candidate):
                return candidate
        return None

    if normalized in alias_map:
        alias_targets = alias_map[normalized]
        for candidate in alias_targets:
            if lookup(candidate):
                return candidate
        return alias_targets[0] if alias_targets else None

    if normalized not in candidates:
        valid = sorted(set(candidates) | set(alias_map.keys()) | {"auto"})
        raise ValueError(
            f"Unknown Linux {category} provider '{preference}'. Valid options: {valid}"
        )

    return normalized
