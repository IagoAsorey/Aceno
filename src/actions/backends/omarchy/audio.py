"""Omarchy audio and media playback actions."""

from __future__ import annotations

from src.actions.base import AxisCommandAction, CommandAction


class VolumeAction(AxisCommandAction):
    """Adjusts system audio output volume via omarchy-audio-output-volume."""

    def __init__(self, step: int = 10) -> None:
        super().__init__(
            binary_name="omarchy-audio-output-volume",
            positive_args=[f"+{step}"],
            negative_args=[f"-{step}"],
            positive_label="VOLUME +",
            negative_label="VOLUME -",
            positive_color=(255, 200, 0),
            negative_color=(255, 200, 0),
        )


class VolumeMuteAction(CommandAction):
    """Toggles system audio output mute via omarchy-audio-output-volume mute-toggle."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="omarchy-audio-output-volume",
            args=["mute-toggle"],
            label="VOLUME MUTE",
            color=(255, 200, 0),
        )


class MediaPlayPauseAction(CommandAction):
    """Toggles media playback (Play/Pause) via omarchy-shell media playPause."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="omarchy-shell",
            args=["media", "playPause"],
            label="PLAY / PAUSE",
            color=(255, 200, 0),
        )


class MediaNextPreviousAction(AxisCommandAction):
    """Skips to the next or previous media track/video via omarchy-shell media next/previous."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="omarchy-shell",
            positive_args=["media", "next"],
            negative_args=["media", "previous"],
            positive_label="NEXT TRACK",
            negative_label="PREV TRACK",
            positive_color=(255, 200, 0),
            negative_color=(255, 200, 0),
        )
