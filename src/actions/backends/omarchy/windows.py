"""Hyprland / Omarchy window and workspace control actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.actions.base import AxisAction, AxisCommandAction, BaseAction, CommandAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class WorkspaceSwitchAction(AxisCommandAction):
    """Switches to the next or previous Hyprland workspace."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="hyprctl",
            positive_args=["dispatch", "workspace", "+1"],
            negative_args=["dispatch", "workspace", "-1"],
            positive_label="WORKSPACE +",
            negative_label="WORKSPACE -",
            positive_color=(255, 200, 0),
            negative_color=(255, 200, 0),
        )


class WindowFullscreenAction(CommandAction):
    """Toggles fullscreen mode on the active Hyprland window."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="hyprctl",
            args=["dispatch", "fullscreen", "0"],
            label="FULLSCREEN",
            color=(255, 200, 0),
        )


class WindowFloatToggleAction(CommandAction):
    """Toggles floating pop-out window mode via omarchy-hyprland-window-pop."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="omarchy-hyprland-window-pop",
            args=[],
            label="WINDOW POP",
            color=(255, 200, 0),
        )


class WindowCloseAction(CommandAction):
    """Closes the active Hyprland window."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="hyprctl",
            args=["dispatch", "killactive"],
            label="CLOSE WINDOW",
            color=(0, 0, 255),
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Hyprland window and workspace actions."""
    workspace = WorkspaceSwitchAction()
    return {
        "workspace": workspace,
        "workspace_next": workspace.positive,
        "workspace_prev": workspace.negative,
        "window_fullscreen": WindowFullscreenAction(),
        "window_float": WindowFloatToggleAction(),
        "window_close": WindowCloseAction(),
    }
