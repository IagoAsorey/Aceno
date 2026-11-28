"""Omarchy microphone actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.actions.base import AxisAction, BaseAction, CommandAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class MicMuteAction(CommandAction):
    """Toggles microphone mute via omarchy-audio-input-mute."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="omarchy-audio-input-mute",
            args=[],
            label="MIC MUTE",
            color=(255, 200, 0),
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Omarchy microphone input actions."""
    return {
        "mic_mute": MicMuteAction(),
    }
