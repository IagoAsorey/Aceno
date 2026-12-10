"""Linux window, workspace, and tab control actions with pluggable desktop providers."""

from __future__ import annotations

from abc import ABC, abstractmethod
import os
from pathlib import Path
import shutil
from typing import TYPE_CHECKING, Callable, Mapping, Optional

from src.actions.backends.linux.providers import get_provider_preference, warn_once
from src.actions.base import (
    AxisAction,
    AxisCommandAction,
    BaseAction,
    CallbackAction,
)

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class WorkspaceSwitchAction(AxisCommandAction):
    """Switches to the next or previous desktop workspace."""


class WindowSwitchAction(AxisCommandAction):
    """Cycles windows within the active workspace."""


class BrowserTabAction(AxisCommandAction):
    """Cycles browser or application tabs via keyboard shortcut dispatch."""


class _NoOpAxisAction(AxisAction):
    """Placeholder AxisAction returned when the active desktop environment is unsupported."""

    def __init__(self, positive_label: str, negative_label: str) -> None:
        self.positive = CallbackAction(lambda: None, label=positive_label)
        self.negative = CallbackAction(lambda: None, label=negative_label)


class DesktopProvider(ABC):
    """Pluggable provider interface for Linux compositor / desktop environment actions.

    Future desktop providers (e.g. Sway, GNOME, KDE Plasma, X11) can implement this
    contract and register themselves in `DESKTOP_PROVIDERS` without changing routing
    or Web UI code.
    """

    name: str

    @abstractmethod
    def build_workspace_action(self) -> AxisAction:
        """Creates the next/previous workspace action."""

    @abstractmethod
    def build_window_switch_action(self) -> AxisAction:
        """Creates the next/previous window cycling action."""

    @abstractmethod
    def build_browser_tab_action(self) -> AxisAction:
        """Creates the next/previous browser tab action."""


def detect_hyprland_dialect(
    env: Optional[Mapping[str, str]] = None,
    *,
    lua_config_paths: Optional[tuple[Path, ...]] = None,
) -> str:
    """Detects whether the active Hyprland installation uses Lua or classic dispatchers."""
    environ = env if env is not None else os.environ
    if lua_config_paths is None:
        xdg_config = Path(environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
        lua_config_paths = (
            xdg_config / "hypr" / "hyprland.lua",
            Path("/usr/share/omarchy/default/hypr/omarchy.lua"),
        )
    if any(path.is_file() for path in lua_config_paths):
        return "lua"
    return "classic"


class HyprlandDesktopProvider(DesktopProvider):
    """Hyprland compositor provider supporting both classic and Lua Hyprland dispatchers."""

    name = "hyprland"

    def __init__(
        self,
        dialect: str = "auto",
        *,
        env: Optional[Mapping[str, str]] = None,
    ) -> None:
        normalized = dialect.strip().lower() or "auto"
        if normalized == "auto":
            self.dialect = detect_hyprland_dialect(env=env)
        elif normalized in ("classic", "lua"):
            self.dialect = normalized
        else:
            raise ValueError(
                f"Unknown Hyprland dialect '{dialect}'. Expected 'auto', 'classic', or 'lua'."
            )

    def build_workspace_action(self) -> AxisAction:
        if self.dialect == "lua":
            return WorkspaceSwitchAction(
                binary_name="hyprctl",
                positive_args=["dispatch", 'hl.dsp.focus({ workspace = "m+1" })'],
                negative_args=["dispatch", 'hl.dsp.focus({ workspace = "m-1" })'],
                positive_label="WORKSPACE +",
                negative_label="WORKSPACE -",
            )
        return WorkspaceSwitchAction(
            binary_name="hyprctl",
            positive_args=["dispatch", "workspace", "m+1"],
            negative_args=["dispatch", "workspace", "m-1"],
            positive_label="WORKSPACE +",
            negative_label="WORKSPACE -",
        )

    def build_window_switch_action(self) -> AxisAction:
        if self.dialect == "lua":
            return WindowSwitchAction(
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
        return WindowSwitchAction(
            binary_name="hyprctl",
            positive_args=[
                "--batch",
                "dispatch cyclenext ; dispatch bringactivetotop",
            ],
            negative_args=[
                "--batch",
                "dispatch alterzorder bottom ; dispatch cyclenext prev",
            ],
            positive_label="NEXT WINDOW",
            negative_label="PREV WINDOW",
        )

    def build_browser_tab_action(self) -> AxisAction:
        return BrowserTabAction(
            binary_name="wtype",
            positive_args=["-M", "ctrl", "-k", "Tab", "-m", "ctrl"],
            negative_args=[
                "-M",
                "ctrl",
                "-M",
                "shift",
                "-k",
                "Tab",
                "-m",
                "shift",
                "-m",
                "ctrl",
            ],
            positive_label="NEXT TAB",
            negative_label="PREV TAB",
        )


class UnsupportedDesktopProvider(DesktopProvider):
    """Graceful fallback when no supported Linux desktop provider is detected."""

    name = "unsupported"

    def __init__(self, detected_desktop: str = "") -> None:
        self.detected_desktop = detected_desktop
        detail = f" ({detected_desktop})" if detected_desktop else ""
        warn_once(
            f"unsupported-desktop-{detected_desktop or 'unknown'}",
            f"No supported Linux desktop window provider detected{detail}. "
            "Currently supported: hyprland. Window/workspace/tab actions will be no-ops.",
        )

    def build_workspace_action(self) -> AxisAction:
        return _NoOpAxisAction("WORKSPACE +", "WORKSPACE -")

    def build_window_switch_action(self) -> AxisAction:
        return _NoOpAxisAction("NEXT WINDOW", "PREV WINDOW")

    def build_browser_tab_action(self) -> AxisAction:
        return _NoOpAxisAction("NEXT TAB", "PREV TAB")


# Pluggable provider registry. New desktop environments (sway, gnome, kde, x11)
# can be added here by implementing DesktopProvider.
DESKTOP_PROVIDERS: dict[str, Callable[[], DesktopProvider]] = {
    "hyprland": lambda: HyprlandDesktopProvider(dialect="auto"),
    "hyprland-classic": lambda: HyprlandDesktopProvider(dialect="classic"),
    "hyprland-lua": lambda: HyprlandDesktopProvider(dialect="lua"),
}


def resolve_desktop_provider(
    preference: str = "auto",
    *,
    env: Optional[Mapping[str, str]] = None,
    which: Optional[Callable[[str], Optional[str]]] = None,
) -> DesktopProvider:
    """Resolves the Linux desktop/compositor provider from config or environment."""
    lookup = which or shutil.which
    normalized = preference.strip().lower() or "auto"
    environ = env if env is not None else os.environ

    if normalized != "auto":
        factory = DESKTOP_PROVIDERS.get(normalized)
        if factory is None:
            valid = sorted(set(DESKTOP_PROVIDERS.keys()) | {"auto"})
            raise ValueError(
                f"Unknown Linux desktop provider '{preference}'. Valid options: {valid}"
            )
        if normalized == "hyprland":
            return HyprlandDesktopProvider(dialect="auto", env=environ)
        return factory()

    current_desktop = (
        environ.get("XDG_CURRENT_DESKTOP")
        or environ.get("XDG_SESSION_DESKTOP")
        or ""
    ).lower()

    if (
        environ.get("HYPRLAND_INSTANCE_SIGNATURE")
        or "hyprland" in current_desktop
        or lookup("hyprctl")
    ):
        return HyprlandDesktopProvider(dialect="auto", env=environ)

    return UnsupportedDesktopProvider(detected_desktop=current_desktop)


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Linux window, workspace, and tab switching actions via DesktopProvider."""
    pref = get_provider_preference(action_cfg, "desktop")
    provider = resolve_desktop_provider(pref)
    workspace = provider.build_workspace_action()
    window_switch = provider.build_window_switch_action()
    browser_tab = provider.build_browser_tab_action()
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
