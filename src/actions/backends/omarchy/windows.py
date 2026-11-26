"""Hyprland / Omarchy window and workspace control actions."""

from __future__ import annotations

from src.actions.base import CommandAction


class WorkspaceSwitchAction(CommandAction):
    """Switches to the next or previous Hyprland workspace."""

    def __init__(self, next_workspace: bool) -> None:
        delta = "+1" if next_workspace else "-1"
        label = "WORKSPACE +" if next_workspace else "WORKSPACE -"
        super().__init__(
            binary_name="hyprctl",
            args=["dispatch", "workspace", delta],
            label=label,
            color=(255, 200, 0),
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
