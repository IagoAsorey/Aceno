"""Registry for selecting OS action backends and building custom TOML actions."""

from __future__ import annotations

import sys
from typing import Optional

from src.actions.backends.linux import LinuxActionBackend
from src.actions.backends.windows import WindowsActionBackend
from src.actions.base import ActionBackend, AxisAction, BaseAction, CommandAction
from src.config.schema import ActionConfig


class ActionBackendRegistry:
    """Maps configured backend names to OS ActionBackend implementations."""

    def __init__(self, register_defaults: bool = True) -> None:
        self._backends: dict[str, ActionBackend] = {}
        if register_defaults:
            self.register(LinuxActionBackend())
            self.register(WindowsActionBackend())

    def register(self, backend: ActionBackend) -> None:
        """Registers an ActionBackend instance by its `.name`."""
        self._backends[backend.name] = backend

    def resolve_backend_name(
        self, name: str, platform: Optional[str] = None
    ) -> str:
        """Resolves backend aliases such as 'auto' to a concrete backend name."""
        normalized = name.strip().lower()
        if normalized == "auto":
            plat = (platform or sys.platform).lower()
            if plat.startswith("linux"):
                return "linux"
            if plat.startswith("win"):
                return "windows"
            raise ValueError(
                f"Unsupported platform '{plat}' for automatic action backend selection."
            )
        return normalized

    def get(self, name: str, platform: Optional[str] = None) -> ActionBackend:
        """Returns the registered backend for `name` (or raises ValueError if unknown)."""
        resolved = self.resolve_backend_name(name, platform=platform)
        backend = self._backends.get(resolved)
        if backend is None:
            raise ValueError(
                f"Unknown action backend '{name}'. Available: {sorted(self._backends)}"
            )
        return backend

    def create_actions(
        self, action_cfg: Optional[ActionConfig] = None
    ) -> dict[str, BaseAction | AxisAction]:
        """Builds backend actions plus any custom CLI actions defined in TOML."""
        cfg = action_cfg or ActionConfig()
        backend = self.get(cfg.backend)
        actions = backend.build_actions(cfg)

        for action_name, spec in cfg.custom.items():
            binary, *args = spec.command
            actions[action_name] = CommandAction(
                binary_name=binary,
                args=list(args),
                label=spec.label or action_name.upper(),
            )
        return actions


def create_actions(
    action_cfg: Optional[ActionConfig] = None,
) -> dict[str, BaseAction | AxisAction]:
    """Convenience helper to build actions using the default ActionBackendRegistry."""
    return ActionBackendRegistry().create_actions(action_cfg)
