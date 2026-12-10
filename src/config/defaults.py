"""Built-in base configuration preset and local TOML bootstrapper."""

from __future__ import annotations

from dataclasses import fields
import json
from pathlib import Path
from typing import Any, Optional

from src.config.schema import (
    BASE_DIR,
    DEFAULT_CONFIG_PATH,
    ActionConfig,
    AppConfig,
    BindingRule,
    CameraConfig,
    DetectorConfig,
    GestureConfig,
    ProcessingConfig,
    UIConfig,
)
from src.config.writer import atomic_write_text, format_bindings_toml

DEFAULT_BINDINGS: dict[str, list[BindingRule]] = {
    "Right": [
        BindingRule(gesture="pinch", action="play_pause", fingers=("thumb", "index")),
        BindingRule(
            gesture="pinch",
            action="volume_mute",
            fingers=("thumb", "index", "middle"),
        ),
        BindingRule(
            gesture="pinch_wheel",
            action="volume",
            fingers=("thumb", "index"),
            threshold=0.12,
        ),
        BindingRule(
            gesture="pinch_swipe_horizontal",
            action="media_track",
            fingers=("thumb", "index"),
            threshold=0.05,
        ),
    ],
    "Left": [
        BindingRule(
            gesture="pose_swipe_horizontal",
            action="workspace",
            fingers=("index", "middle"),
            threshold=0.08,
        ),
        BindingRule(
            gesture="pose_swipe_horizontal",
            action="browser_tab",
            fingers=("index", "middle", "ring"),
            threshold=0.05,
        ),
        BindingRule(
            gesture="pose_swipe_horizontal",
            action="window_switch",
            fingers=("thumb", "index", "middle"),
            threshold=0.05,
        ),
    ],
}

_TOML_HELP_COMMENTS = """\
# Available built-in action names:
#   Audio & media: volume (axis), volume_up, volume_down, volume_mute,
#                  play_pause, media_track (axis), next_track, previous_track
#   Microphone:    mic_mute
#   Display:       brightness (axis), brightness_up, brightness_down
#   Windows:       workspace (axis), workspace_next, workspace_prev,
#                  window_switch (axis), window_next, window_prev,
#                  browser_tab (axis), tab_next, tab_prev
#
# Optional Linux provider overrides (defaults to "auto"):
# [actions.providers]
# audio = "wpctl"           # auto | wpctl | pactl | amixer
# media = "dbus"            # auto | playerctl | dbus | gdbus | dbus-send
# brightness = "brightnessctl"  # auto | brightnessctl | light | logind
# desktop = "hyprland"      # auto | hyprland | hyprland-classic | hyprland-lua
#
# Custom CLI action example:
# [actions.custom.open_terminal]
# command = ["alacritty"]
# label = "Terminal"
#
# Optional extra profile example:
# [[profiles.presentation.Right]]
# gesture = "pose_swipe_right"
# fingers = [0, 1, 0, 0, 0]
# action = "workspace_next"
#
# Bindings: [thumb, index, middle, ring, pinky]
# Axis gestures: pinch_swipe_horizontal, pinch_swipe_vertical, pinch_wheel,
#                pose_swipe_horizontal, pose_swipe_vertical
#                (optional: invert, threshold, step)"""


def _format_toml_value(value: Any) -> str:
    """Formats a Python scalar, Path, or sequence as a TOML literal."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, Path):
        try:
            rel = value.relative_to(BASE_DIR)
            return json.dumps(rel.as_posix())
        except ValueError:
            return json.dumps(value.as_posix())
    if isinstance(value, str):
        return json.dumps(value)
    if isinstance(value, (tuple, list)):
        return "[" + ", ".join(_format_toml_value(item) for item in value) + "]"
    return json.dumps(str(value))


def _render_dataclass_section(
    header: str,
    instance: Any,
    skip_fields: frozenset[str] = frozenset(),
) -> str:
    """Serializes a configuration dataclass into a TOML [section] table."""
    lines = [f"[{header}]"]
    for field_info in fields(instance):
        if field_info.name in skip_fields:
            continue
        val = getattr(instance, field_info.name)
        lines.append(f"{field_info.name} = {_format_toml_value(val)}")
    return "\n".join(lines)


def build_default_config() -> AppConfig:
    """Builds a fresh in-memory AppConfig using schema defaults and starter bindings."""
    return AppConfig(
        bindings={hand: list(rules) for hand, rules in DEFAULT_BINDINGS.items()},
    )


def render_default_config_toml() -> str:
    """Renders the complete starter TOML configuration from schema defaults and DEFAULT_BINDINGS."""
    sections = [
        _render_dataclass_section("camera", CameraConfig()),
        _render_dataclass_section("ui", UIConfig()),
        _render_dataclass_section("detector", DetectorConfig()),
        _render_dataclass_section("processing", ProcessingConfig()),
        _render_dataclass_section("gestures", GestureConfig()),
        _render_dataclass_section(
            "actions",
            ActionConfig(),
            skip_fields=frozenset({"providers", "custom"}),
        ),
        _TOML_HELP_COMMENTS,
        format_bindings_toml(DEFAULT_BINDINGS),
    ]
    return "\n\n".join(part for part in sections if part) + "\n"


def ensure_config_file(path: Optional[Path] = None) -> Path:
    """Creates a starter configuration file at `path` if it does not already exist."""
    target = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if target.is_file():
        return target

    target.parent.mkdir(parents=True, exist_ok=True)
    atomic_write_text(target, render_default_config_toml())
    return target
