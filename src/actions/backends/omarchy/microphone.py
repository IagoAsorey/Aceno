"""Omarchy microphone actions."""

from __future__ import annotations

from src.actions.base import CommandAction


class MicMuteAction(CommandAction):
    """Toggles microphone mute via omarchy-audio-input-mute."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="omarchy-audio-input-mute",
            args=[],
            label="MIC MUTE",
            color=(255, 200, 0),
        )
