"""Omarchy display brightness actions."""

from __future__ import annotations

from src.actions.base import CommandAction


class BrightnessAction(CommandAction):
    """Adjusts display brightness via omarchy-brightness-display."""

    def __init__(self, increase: bool, step: int = 10) -> None:
        arg = f"+{step}%" if increase else f"{step}%-"
        label = "BRIGHTNESS +" if increase else "BRIGHTNESS -"
        color = (0, 255, 0) if increase else (0, 0, 255)
        super().__init__(
            binary_name="omarchy-brightness-display",
            args=[arg],
            label=label,
            color=color,
        )
