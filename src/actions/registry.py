"""Registry for selecting OS action backends."""

from __future__ import annotations

from typing import Optional

from src.actions.backends.omarchy import OmarchyActionBackend
from src.actions.base import ActionBackend, BaseAction
from src.settings.schema import ActionConfig


class ActionBackendRegistry:
    """Maps configured backend names to OS ActionBackend implementations."""

    def __init__(self, register_defaults: bool = True) -> None:
        self._backends: dict[str, ActionBackend] = {}
        if register_defaults:
            self.register(OmarchyActionBackend())

    def register(self, backend: ActionBackend) -> None:
        """Registers an ActionBackend instance by its `.name`."""
        self._backends[backend.name] = backend

    def resolve_backend_name(self, name: str) -> str:
        """Resolves backend aliases such as 'auto' to a concrete backend name."""
        if name == "auto":
            # Extension point for future platform-based selection (e.g. linux / windows)
            return "omarchy"
        return name

    def get(self, name: str) -> ActionBackend:
        """Returns the registered backend for `name` (or raises ValueError if unknown)."""
        resolved = self.resolve_backend_name(name)
        backend = self._backends.get(resolved)
        if backend is None:
            raise ValueError(
                f"Unknown action backend '{name}'. Available: {sorted(self._backends)}"
            )
        return backend

    def create_actions(self, action_cfg: Optional[ActionConfig] = None) -> dict[str, BaseAction]:
        """Builds the action dictionary for the configured backend."""
        cfg = action_cfg or ActionConfig()
        backend = self.get(cfg.backend)
        return backend.build_actions(cfg)


def create_actions(action_cfg: Optional[ActionConfig] = None) -> dict[str, BaseAction]:
    """Convenience helper to build actions using the default ActionBackendRegistry."""
    return ActionBackendRegistry().create_actions(action_cfg)
