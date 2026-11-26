"""Omarchy Linux action backend."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.actions.backends.omarchy.audio import (
    MediaNextPreviousAction,
    MediaPlayPauseAction,
    VolumeAction,
    VolumeMuteAction,
)
from src.actions.backends.omarchy.brightness import (
    BrightnessAction,
    NightlightToggleAction,
)
from src.actions.backends.omarchy.microphone import MicMuteAction
from src.actions.backends.omarchy.windows import (
    WindowCloseAction,
    WindowFloatToggleAction,
    WindowFullscreenAction,
    WorkspaceSwitchAction,
)
from src.actions.base import ActionBackend, AxisAction, BaseAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class OmarchyActionBackend(ActionBackend):
    """Action backend using Omarchy CLI utilities and Hyprland IPC."""

    name = "omarchy"

    def build_actions(
        self, action_cfg: ActionConfig
    ) -> dict[str, BaseAction | AxisAction]:
        """Creates the catalog of Omarchy and Hyprland actions."""
        volume = VolumeAction(step=action_cfg.volume_step)
        media_track = MediaNextPreviousAction()
        brightness = BrightnessAction(step=action_cfg.brightness_step)

        return {
            # Audio & media (output: axis actions + individual aliases)
            "volume": volume,
            "volume_up": volume.positive,
            "volume_down": volume.negative,
            "volume_mute": VolumeMuteAction(),
            "play_pause": MediaPlayPauseAction(),
            "media_track": media_track,
            "next_track": media_track.positive,
            "previous_track": media_track.negative,
            # Microphone (input)
            "mic_mute": MicMuteAction(),
            # Display & nightlight (axis action + individual aliases)
            "brightness": brightness,
            "brightness_up": brightness.positive,
            "brightness_down": brightness.negative,
            "nightlight_toggle": NightlightToggleAction(),
            # Hyprland windows & workspaces
            "workspace_next": WorkspaceSwitchAction(next_workspace=True),
            "workspace_prev": WorkspaceSwitchAction(next_workspace=False),
            "window_fullscreen": WindowFullscreenAction(),
            "window_float": WindowFloatToggleAction(),
            "window_close": WindowCloseAction(),
        }


__all__ = [
    "BrightnessAction",
    "MediaNextPreviousAction",
    "MediaPlayPauseAction",
    "MicMuteAction",
    "NightlightToggleAction",
    "OmarchyActionBackend",
    "VolumeAction",
    "VolumeMuteAction",
    "WindowCloseAction",
    "WindowFloatToggleAction",
    "WindowFullscreenAction",
    "WorkspaceSwitchAction",
]
