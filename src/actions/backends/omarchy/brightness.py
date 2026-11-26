"""Omarchy brightness and nightlight actions."""

from __future__ import annotations

from src.actions.base import AxisCommandAction, CommandAction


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
