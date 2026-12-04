"""Hyprland / Omarchy window and workspace control actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.actions.base import AxisAction, AxisCommandAction, BaseAction, CommandAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class WorkspaceSwitchAction(AxisCommandAction):
    """Switches to the next or previous Hyprland workspace on the focused monitor."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="hyprctl",
            positive_args=["dispatch", 'hl.dsp.focus({ workspace = "m+1" })'],
            negative_args=["dispatch", 'hl.dsp.focus({ workspace = "m-1" })'],
            positive_label="WORKSPACE +",
            negative_label="WORKSPACE -",
        )


class WindowSwitchAction(AxisCommandAction):
    """Cycles windows within the current workspace (Alt+Tab / Alt+Shift+Tab equivalent)."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="hyprctl",
            positive_args=[
                "--batch",
                "dispatch hl.dsp.window.cycle_next() ; dispatch hl.dsp.window.bring_to_top()",
            ],
            negative_args=[
                "--batch",
                'dispatch hl.dsp.window.alter_zorder({ mode = "bottom" }) ; dispatch hl.dsp.window.cycle_next({ next = false })',
            ],
            positive_label="NEXT WINDOW",
            negative_label="PREV WINDOW",
        )


class BrowserTabAction(AxisCommandAction):
    """Cycles browser or application tabs via Ctrl+Tab / Ctrl+Shift+Tab."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="wtype",
            positive_args=["-M", "ctrl", "-k", "Tab", "-m", "ctrl"],
            negative_args=["-M", "ctrl", "-M", "shift", "-k", "Tab", "-m", "shift", "-m", "ctrl"],
            positive_label="NEXT TAB",
            negative_label="PREV TAB",
        )


class WindowFloatToggleAction(CommandAction):
    """Toggles floating pop-out window mode via omarchy-hyprland-window-pop."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="omarchy-hyprland-window-pop",
            args=[],
            label="WINDOW POP",
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Hyprland/Omarchy window, workspace, and tab switching actions."""
    workspace = WorkspaceSwitchAction()
    window_switch = WindowSwitchAction()
    browser_tab = BrowserTabAction()
    return {
        "workspace": workspace,
        "workspace_next": workspace.positive,
        "workspace_prev": workspace.negative,
        "window_switch": window_switch,
        "window_next": window_switch.positive,
        "window_prev": window_switch.negative,
        "browser_tab": browser_tab,
        "tab_next": browser_tab.positive,
        "tab_prev": browser_tab.negative,
        "window_float": WindowFloatToggleAction(),
    }
