"""Windows 11 / 10 virtual desktop, window cycling, and browser tab actions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional, Sequence

from src.actions.backends.windows.win32_input import (
    VK_CONTROL,
    VK_ESCAPE,
    VK_LEFT,
    VK_LWIN,
    VK_MENU,
    VK_RIGHT,
    VK_SHIFT,
    VK_TAB,
    send_key_combo,
)
from src.actions.base import AxisAction, BaseAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class _KeyComboAction(BaseAction):
    """Executes a native Win32 keyboard shortcut via SendInput."""

    def __init__(
        self,
        vk_codes: Sequence[int],
        label: str,
        *,
        key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
    ) -> None:
        self.vk_codes: tuple[int, ...] = tuple(vk_codes)
        self.label = label
        self._key_sender = key_sender

    def execute(self) -> str:
        sender = self._key_sender or send_key_combo
        sender(self.vk_codes)
        return self.label


class WorkspaceSwitchAction(AxisAction):
    """Switches Windows 11 / 10 Virtual Desktops via Win+Ctrl+Right / Win+Ctrl+Left."""

    def __init__(
        self,
        *,
        key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
    ) -> None:
        self.positive: BaseAction = _KeyComboAction(
            (VK_LWIN, VK_CONTROL, VK_RIGHT),
            label="WORKSPACE +",
            key_sender=key_sender,
        )
        self.negative: BaseAction = _KeyComboAction(
            (VK_LWIN, VK_CONTROL, VK_LEFT),
            label="WORKSPACE -",
            key_sender=key_sender,
        )


class WindowSwitchAction(AxisAction):
    """Cycles windows on the current desktop via Alt+Esc / Alt+Shift+Esc."""

    def __init__(
        self,
        *,
        key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
    ) -> None:
        self.positive: BaseAction = _KeyComboAction(
            (VK_MENU, VK_ESCAPE),
            label="NEXT WINDOW",
            key_sender=key_sender,
        )
        self.negative: BaseAction = _KeyComboAction(
            (VK_MENU, VK_SHIFT, VK_ESCAPE),
            label="PREV WINDOW",
            key_sender=key_sender,
        )


class BrowserTabAction(AxisAction):
    """Cycles browser or application tabs via Ctrl+Tab / Ctrl+Shift+Tab."""

    def __init__(
        self,
        *,
        key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
    ) -> None:
        self.positive: BaseAction = _KeyComboAction(
            (VK_CONTROL, VK_TAB),
            label="NEXT TAB",
            key_sender=key_sender,
        )
        self.negative: BaseAction = _KeyComboAction(
            (VK_CONTROL, VK_SHIFT, VK_TAB),
            label="PREV TAB",
            key_sender=key_sender,
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Windows virtual desktop, window switching, and tab actions."""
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
    }
