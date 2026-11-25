"""Omarchy Linux action backend."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.actions.backends.omarchy.audio import (
    MediaNextAction,
    MediaPlayPauseAction,
    MediaPreviousAction,
    VolumeAction,
)
from src.actions.backends.omarchy.brightness import BrightnessAction
from src.actions.base import ActionBackend, BaseAction

if TYPE_CHECKING:
    from src.settings.schema import ActionConfig


class OmarchyActionBackend(ActionBackend):
    """Action backend using Omarchy CLI utilities (omarchy-audio-*, omarchy-brightness-*, omarchy-shell)."""

    name = "omarchy"

    def build_actions(self, action_cfg: ActionConfig) -> dict[str, BaseAction]:
        """Creates the default set of Omarchy system actions."""
        return {
            "volume_up": VolumeAction(increase=True, step=action_cfg.volume_step),
            "volume_down": VolumeAction(increase=False, step=action_cfg.volume_step),
            "brightness_up": BrightnessAction(
                increase=True, step=action_cfg.brightness_step
            ),
            "brightness_down": BrightnessAction(
                increase=False, step=action_cfg.brightness_step
            ),
            "play_pause": MediaPlayPauseAction(),
            "next_track": MediaNextAction(),
            "previous_track": MediaPreviousAction(),
        }


__all__ = [
    "BrightnessAction",
    "MediaNextAction",
    "MediaPlayPauseAction",
    "MediaPreviousAction",
    "OmarchyActionBackend",
    "VolumeAction",
]
