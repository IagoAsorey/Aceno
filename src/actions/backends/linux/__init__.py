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

    def build_actions(
        self, action_cfg: ActionConfig
    ) -> dict[str, BaseAction | AxisAction]:
        """Discovers sibling modules exposing `build_actions(action_cfg)`."""
        actions: dict[str, BaseAction | AxisAction] = {}
        for module_info in sorted(
            pkgutil.iter_modules(__path__), key=lambda info: info.name
        ):
            if module_info.name.startswith("_"):
                continue
            module = importlib.import_module(f"{__name__}.{module_info.name}")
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
