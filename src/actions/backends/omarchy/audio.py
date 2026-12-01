"""Omarchy audio and media playback actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.actions.base import (
    ActionStepSpec,
    AxisAction,
    AxisCommandAction,
    BaseAction,
    CommandAction,
)

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class VolumeAction(AxisCommandAction):
    """Adjusts system audio output volume via omarchy-audio-output-volume."""

    def __init__(self, step: int = 10) -> None:
        self.step = step
        self.step_spec = ActionStepSpec(default=step, min_value=1, max_value=50, unit="%")
        super().__init__(
            binary_name="omarchy-audio-output-volume",
            positive_args=[f"+{step}"],
            negative_args=[f"-{step}"],
            positive_label="VOLUME +",
            negative_label="VOLUME -",
            positive_color=(255, 200, 0),
            negative_color=(255, 200, 0),
        )

    def with_step(self, step: int) -> VolumeAction:
        """Returns a VolumeAction configured with a per-binding step percentage."""
        return VolumeAction(step=step)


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


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Omarchy output audio and media playback actions."""
    volume = VolumeAction(step=action_cfg.volume_step)
    media_track = MediaNextPreviousAction()
    return {
        "volume": volume,
        "volume_up": volume.positive,
        "volume_down": volume.negative,
        "volume_mute": VolumeMuteAction(),
        "play_pause": MediaPlayPauseAction(),
        "media_track": media_track,
        "next_track": media_track.positive,
        "previous_track": media_track.negative,
    }
