"""TOML configuration loader and validator."""

from __future__ import annotations

from dataclasses import fields
import math
from pathlib import Path
import tomllib
from typing import Any, Callable, Optional, TypeVar

from src.config.schema import (
    BASE_DIR,
    DEFAULT_CONFIG_PATH,
    VALID_CAMERA_BACKENDS,
    ActionConfig,
    AppConfig,
    BindingRule,
    CameraConfig,
    CustomActionSpec,
    DetectorConfig,
    GestureConfig,
    ProcessingConfig,
    UIConfig,
)
from src.config.writer import normalize_fingers

_SectionT = TypeVar("_SectionT")


def _resolve_model_path(raw_path: str | Path) -> Path:
    """Resolves a relative model path against the project root directory."""
    path = Path(raw_path)
    return path if path.is_absolute() else BASE_DIR / path


def parse_bindings(raw_bindings: dict[str, Any]) -> dict[str, list[BindingRule]]:
    """Validates and normalizes per-hand gesture binding rules from TOML data."""
    if not isinstance(raw_bindings, dict):
        raise ValueError("'bindings' section must be a table mapping hand labels to rule lists.")

    parsed: dict[str, list[BindingRule]] = {}
    for hand_label, raw_rules in raw_bindings.items():
        if not isinstance(raw_rules, list):
            raise ValueError(f"'bindings.{hand_label}' must be a list of binding tables.")
        hand_rules: list[BindingRule] = []
        for idx, rule in enumerate(raw_rules):
            if not isinstance(rule, dict):
                raise ValueError(f"'bindings.{hand_label}[{idx}]' must be a table.")
            gesture = rule.get("gesture")
            action = rule.get("action")
            if not isinstance(gesture, str) or not gesture.strip():
                raise ValueError(
                    f"'bindings.{hand_label}[{idx}].gesture' must be a non-empty string."
                )
            if not isinstance(action, str) or not action.strip():
                raise ValueError(
                    f"'bindings.{hand_label}[{idx}].action' must be a non-empty string."
                )
            raw_fingers = rule.get("fingers")
            fingers = normalize_fingers(raw_fingers) if raw_fingers is not None else None

            raw_threshold = rule.get("threshold")
            threshold: Optional[float] = None
            if raw_threshold is not None:
                if (
                    isinstance(raw_threshold, bool)
                    or not isinstance(raw_threshold, (int, float))
                    or not math.isfinite(float(raw_threshold))
                    or float(raw_threshold) <= 0
                ):
                    raise ValueError(
                        f"'bindings.{hand_label}[{idx}].threshold' must be a positive number."
                    )
                threshold = float(raw_threshold)

            raw_step = rule.get("step")
            step: Optional[int] = None
            if raw_step is not None:
                if (
                    isinstance(raw_step, bool)
                    or not isinstance(raw_step, int)
                    or raw_step <= 0
                ):
                    raise ValueError(
                        f"'bindings.{hand_label}[{idx}].step' must be a positive integer."
                    )
                step = int(raw_step)

            hand_rules.append(
                BindingRule(
                    gesture=gesture.strip(),
                    action=action.strip(),
                    fingers=fingers,
                    invert=bool(rule.get("invert", False)),
                    threshold=threshold,
                    step=step,
                )
            )
        parsed[str(hand_label)] = hand_rules
    return parsed


def _parse_custom_actions(raw_custom: Any) -> dict[str, CustomActionSpec]:
    """Validates and parses [actions.custom.<name>] tables from TOML data."""
    if not raw_custom:
        return {}
    if not isinstance(raw_custom, dict):
        raise ValueError("'actions.custom' must be a table of custom action definitions.")

    parsed: dict[str, CustomActionSpec] = {}
    for name, spec in raw_custom.items():
        if not isinstance(spec, dict):
            raise ValueError(f"'actions.custom.{name}' must be a table.")
        raw_cmd = spec.get("command")
        if (
            not isinstance(raw_cmd, list)
            or not raw_cmd
            or not all(isinstance(arg, str) and arg for arg in raw_cmd)
        ):
            raise ValueError(
                f"'actions.custom.{name}.command' must be a non-empty list of strings."
            )
        label = str(spec.get("label", "")).strip()
        raw_color = spec.get("color")
        if raw_color is not None:
            if (
                not isinstance(raw_color, list)
                or len(raw_color) != 3
                or not all(isinstance(c, int) for c in raw_color)
            ):
                raise ValueError(
                    f"'actions.custom.{name}.color' must be a 3-int BGR list [B, G, R]."
                )
            color = (int(raw_color[0]), int(raw_color[1]), int(raw_color[2]))
        else:
            color = (200, 200, 255)

        parsed[str(name)] = CustomActionSpec(
            command=tuple(raw_cmd),
            label=label,
            color=color,
        )
    return parsed


def _parse_profiles(
    raw_profiles: Any,
) -> dict[str, dict[str, list[BindingRule]]]:
    """Validates and parses [profiles.<name>] binding tables from TOML data."""
    if not raw_profiles:
        return {}
    if not isinstance(raw_profiles, dict):
        raise ValueError("'profiles' section must be a table of profile definitions.")

    parsed: dict[str, dict[str, list[BindingRule]]] = {}
    for profile_name, profile_bindings in raw_profiles.items():
        if not isinstance(profile_bindings, dict):
            raise ValueError(
                f"'profiles.{profile_name}' must be a table mapping hand labels to rule lists."
            )
        parsed[str(profile_name)] = parse_bindings(profile_bindings)
    return parsed


def _merge_toml_sections(
    base_data: dict[str, Any], override_data: dict[str, Any]
) -> dict[str, Any]:
    """Merges top-level TOML tables so custom configs inherit unspecified defaults."""
    merged: dict[str, Any] = dict(base_data)
    for section in (
        "camera",
        "ui",
        "detector",
        "processing",
        "gestures",
        "actions",
        "bindings",
        "profiles",
    ):
        base_sec = base_data.get(section)
        user_sec = override_data.get(section)
        if isinstance(base_sec, dict) and isinstance(user_sec, dict):
            combined = {**base_sec, **user_sec}
            if (
                section == "actions"
                and isinstance(base_sec.get("custom"), dict)
                and isinstance(user_sec.get("custom"), dict)
            ):
                combined["custom"] = {**base_sec["custom"], **user_sec["custom"]}
            merged[section] = combined
        elif section in override_data:
            merged[section] = override_data[section]
    return merged


def _load_section(
    section_cls: type[_SectionT],
    raw: Any,
    *,
    section_name: str,
    converters: Optional[dict[str, Callable[[Any], Any]]] = None,
) -> _SectionT:
    """Populates a configuration dataclass from a TOML table using schema defaults and types."""
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ValueError(f"'{section_name}' section must be a table.")

    defaults = section_cls()
    custom_converters = converters or {}
    kwargs: dict[str, Any] = {}

    for field_info in fields(section_cls):
        name = field_info.name
        default = getattr(defaults, name)
        value = raw.get(name, default)

        if converter := custom_converters.get(name):
            kwargs[name] = converter(value)
        elif isinstance(default, bool):
            kwargs[name] = bool(value)
        elif isinstance(default, int):
            kwargs[name] = int(value)
        elif isinstance(default, float):
            kwargs[name] = float(value)
        elif isinstance(default, str):
            kwargs[name] = str(value)
        elif isinstance(default, tuple):
            if not isinstance(value, (list, tuple)):
                raise ValueError(
                    f"'{section_name}.{name}' must be a list of strings."
                )
            kwargs[name] = tuple(str(item) for item in value)
        else:
            kwargs[name] = value

    return section_cls(**kwargs)


def _validate_config(
    camera: CameraConfig,
    ui: UIConfig,
    detector: DetectorConfig,
    actions: ActionConfig,
) -> None:
    """Validates basic positive bounds on loaded runtime configuration values."""
    if camera.width <= 0 or camera.height <= 0:
        raise ValueError("'camera.width' and 'camera.height' must be positive integers.")
    if camera.fps <= 0 or camera.buffer_size <= 0:
        raise ValueError("'camera.fps' and 'camera.buffer_size' must be positive integers.")
    if camera.backend not in VALID_CAMERA_BACKENDS:
        raise ValueError(
            f"'camera.backend' must be one of {list(VALID_CAMERA_BACKENDS)}, "
            f"got '{camera.backend}'."
        )
    if ui.hud_feedback_duration_sec < 0:
        raise ValueError("'ui.hud_feedback_duration_sec' must be >= 0.")
    if detector.max_num_hands <= 0:
        raise ValueError("'detector.max_num_hands' must be a positive integer.")
    if actions.volume_step <= 0 or actions.brightness_step <= 0:
        raise ValueError("'actions.volume_step' and 'actions.brightness_step' must be positive integers.")


def load_config(path: Optional[Path | str] = None) -> AppConfig:
    """Loads and validates an AppConfig from a TOML file."""
    config_path = Path(path) if path is not None else DEFAULT_CONFIG_PATH
    if not config_path.is_file():
        raise FileNotFoundError(f"Configuration file not found: {config_path}")

    with config_path.open("rb") as fh:
        data = tomllib.load(fh)

    if (
        config_path.resolve() != DEFAULT_CONFIG_PATH.resolve()
        and DEFAULT_CONFIG_PATH.is_file()
    ):
        with DEFAULT_CONFIG_PATH.open("rb") as base_fh:
            base_data = tomllib.load(base_fh)
        data = _merge_toml_sections(base_data, data)

    camera = _load_section(
        CameraConfig,
        data.get("camera"),
        section_name="camera",
        converters={"backend": lambda v: str(v).strip().lower()},
    )
    ui = _load_section(UIConfig, data.get("ui"), section_name="ui")
    detector = _load_section(
        DetectorConfig,
        data.get("detector"),
        section_name="detector",
        converters={"model_path": _resolve_model_path},
    )
    processing = _load_section(
        ProcessingConfig, data.get("processing"), section_name="processing"
    )
    gestures = _load_section(
        GestureConfig, data.get("gestures"), section_name="gestures"
    )
    actions = _load_section(
        ActionConfig,
        data.get("actions"),
        section_name="actions",
        converters={"custom": _parse_custom_actions},
    )
    _validate_config(camera, ui, detector, actions)

    bindings = parse_bindings(data.get("bindings", {}))
    profiles = _parse_profiles(data.get("profiles"))

    return AppConfig(
        camera=camera,
        ui=ui,
        detector=detector,
        processing=processing,
        gestures=gestures,
        actions=actions,
        bindings=bindings,
        profiles=profiles,
    )
