"""Cross-distro Linux action backend with automatic module discovery."""

from __future__ import annotations

import importlib
import pkgutil
from typing import TYPE_CHECKING

from src.actions.base import ActionBackend, AxisAction, BaseAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class LinuxActionBackend(ActionBackend):
    """Action backend that auto-discovers cross-distro Linux action modules."""

    name = "linux"
    _BUILTIN_MODULES: tuple[str, ...] = ("audio", "brightness", "microphone", "windows")

    def build_actions(
        self, action_cfg: ActionConfig
    ) -> dict[str, BaseAction | AxisAction]:
        """Discovers sibling modules exposing `build_actions(action_cfg)` (source & frozen safe)."""
        discovered = {
            module_info.name
            for module_info in pkgutil.iter_modules(__path__)
            if not module_info.name.startswith("_")
        }
        module_names = sorted(discovered | set(self._BUILTIN_MODULES))
        actions: dict[str, BaseAction | AxisAction] = {}
        for module_name in module_names:
            module = importlib.import_module(f"{__name__}.{module_name}")
            builder = getattr(module, "build_actions", None)
            if not callable(builder):
                continue
            for action_name, action in builder(action_cfg).items():
                if action_name in actions:
                    raise ValueError(
                        f"Duplicate action '{action_name}' registered by '{module.__name__}'."
                    )
                actions[action_name] = action
        return actions
