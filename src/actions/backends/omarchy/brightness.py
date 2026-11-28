"""Omarchy brightness and nightlight actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.actions.base import AxisAction, AxisCommandAction, BaseAction, CommandAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


class BrightnessAction(AxisCommandAction):
    """Adjusts display brightness via omarchy-brightness-display."""

    def __init__(self, step: int = 10) -> None:
        super().__init__(
            binary_name="omarchy-brightness-display",
            positive_args=[f"+{step}%"],
            negative_args=[f"{step}%-"],
            positive_label="BRIGHTNESS +",
            negative_label="BRIGHTNESS -",
            positive_color=(0, 255, 0),
            negative_color=(0, 0, 255),
        )


class NightlightToggleAction(CommandAction):
    """Toggles display nightlight temperature via omarchy-toggle-nightlight."""

    def __init__(self) -> None:
        super().__init__(
            binary_name="omarchy-toggle-nightlight",
            args=[],
            label="NIGHTLIGHT",
            color=(0, 180, 255),
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Omarchy display brightness and nightlight actions."""
    brightness = BrightnessAction(step=action_cfg.brightness_step)
    return {
        "brightness": brightness,
        "brightness_up": brightness.positive,
        "brightness_down": brightness.negative,
        "nightlight_toggle": NightlightToggleAction(),
    }
