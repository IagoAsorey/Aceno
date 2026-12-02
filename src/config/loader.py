"""TOML configuration loader and validator."""

from __future__ import annotations

import math
from pathlib import Path
import tomllib
from typing import Any, Optional

from src.config.schema import (
    BASE_DIR,
    DEFAULT_CONFIG_PATH,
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
from src.core.types import normalize_fingers


def _resolve_model_path(raw_path: str | Path) -> Path:
    """Resolves a relative model path against the project root directory."""
    path = Path(raw_path)
    return path if path.is_absolute() else BASE_DIR / path


def _parse_bindings(raw_bindings: dict[str, Any]) -> dict[str, list[BindingRule]]:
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
        parsed[str(profile_name)] = _parse_bindings(profile_bindings)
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

    cam_raw = data.get("camera", {})
    ui_raw = data.get("ui", {})
    det_raw = data.get("detector", {})
    proc_raw = data.get("processing", {})
    gest_raw = data.get("gestures", {})
    act_raw = data.get("actions", {})
    bind_raw = data.get("bindings", {})
    prof_raw = data.get("profiles", {})

    camera_defaults = CameraConfig()
    ui_defaults = UIConfig()
    detector_defaults = DetectorConfig()
    processing_defaults = ProcessingConfig()
    gesture_defaults = GestureConfig()
    action_defaults = ActionConfig()

    camera = CameraConfig(
        index=int(cam_raw.get("index", camera_defaults.index)),
        width=int(cam_raw.get("width", camera_defaults.width)),
        height=int(cam_raw.get("height", camera_defaults.height)),
        fps=int(cam_raw.get("fps", camera_defaults.fps)),
        fourcc=str(cam_raw.get("fourcc", camera_defaults.fourcc)),
        buffer_size=int(cam_raw.get("buffer_size", camera_defaults.buffer_size)),
        use_v4l2=bool(cam_raw.get("use_v4l2", camera_defaults.use_v4l2)),
        idle_fps=float(cam_raw.get("idle_fps", camera_defaults.idle_fps)),
        idle_timeout_sec=float(
            cam_raw.get("idle_timeout_sec", camera_defaults.idle_timeout_sec)
        ),
    )
    ui = UIConfig(
        show_preview=bool(ui_raw.get("show_preview", ui_defaults.show_preview)),
        window_name=str(ui_raw.get("window_name", ui_defaults.window_name)),
        hud_feedback_duration_sec=float(
            ui_raw.get("hud_feedback_duration_sec", ui_defaults.hud_feedback_duration_sec)
        ),
    )
    detector = DetectorConfig(
        backend=str(det_raw.get("backend", detector_defaults.backend)),
        model_path=_resolve_model_path(
            det_raw.get("model_path", detector_defaults.model_path)
        ),
        model_url=str(det_raw.get("model_url", detector_defaults.model_url)),
        max_num_hands=int(det_raw.get("max_num_hands", detector_defaults.max_num_hands)),
        min_detection_confidence=float(
            det_raw.get(
                "min_detection_confidence", detector_defaults.min_detection_confidence
            )
        ),
        min_presence_confidence=float(
            det_raw.get(
                "min_presence_confidence", detector_defaults.min_presence_confidence
            )
        ),
        min_tracking_confidence=float(
            det_raw.get(
                "min_tracking_confidence", detector_defaults.min_tracking_confidence
            )
        ),
    )
    processing = ProcessingConfig(
        frame_processors=tuple(
            str(x)
            for x in proc_raw.get(
                "frame_processors", processing_defaults.frame_processors
            )
        ),
        landmark_processors=tuple(
            str(x)
            for x in proc_raw.get(
                "landmark_processors", processing_defaults.landmark_processors
            )
        ),
        inference_width=int(
            proc_raw.get("inference_width", processing_defaults.inference_width)
        ),
        inference_height=int(
            proc_raw.get("inference_height", processing_defaults.inference_height)
        ),
        auto_gamma_target_luma=float(
            proc_raw.get(
                "auto_gamma_target_luma", processing_defaults.auto_gamma_target_luma
            )
        ),
        auto_gamma_low_luma_threshold=float(
            proc_raw.get(
                "auto_gamma_low_luma_threshold",
                processing_defaults.auto_gamma_low_luma_threshold,
            )
        ),
        auto_gamma_min=float(
            proc_raw.get("auto_gamma_min", processing_defaults.auto_gamma_min)
        ),
        auto_gamma_max=float(
            proc_raw.get("auto_gamma_max", processing_defaults.auto_gamma_max)
        ),
        clahe_clip_limit=float(
            proc_raw.get("clahe_clip_limit", processing_defaults.clahe_clip_limit)
        ),
        clahe_tile_grid_size=int(
            proc_raw.get(
                "clahe_tile_grid_size", processing_defaults.clahe_tile_grid_size
            )
        ),
        one_euro_min_cutoff=float(
            proc_raw.get(
                "one_euro_min_cutoff", processing_defaults.one_euro_min_cutoff
            )
        ),
        one_euro_beta=float(
            proc_raw.get("one_euro_beta", processing_defaults.one_euro_beta)
        ),
        one_euro_d_cutoff=float(
            proc_raw.get("one_euro_d_cutoff", processing_defaults.one_euro_d_cutoff)
        ),
        ema_alpha=float(proc_raw.get("ema_alpha", processing_defaults.ema_alpha)),
        reference_palm_size=float(
            proc_raw.get(
                "reference_palm_size", processing_defaults.reference_palm_size
            )
        ),
        min_hand_scale=float(
            proc_raw.get("min_hand_scale", processing_defaults.min_hand_scale)
        ),
        max_hand_scale=float(
            proc_raw.get("max_hand_scale", processing_defaults.max_hand_scale)
        ),
    )
    gestures = GestureConfig(
        swipe_step_threshold=float(
            gest_raw.get("swipe_step_threshold", gesture_defaults.swipe_step_threshold)
        ),
        wheel_angle_threshold=float(
            gest_raw.get("wheel_angle_threshold", gesture_defaults.wheel_angle_threshold)
        ),
        action_cooldown_sec=float(
            gest_raw.get("action_cooldown_sec", gesture_defaults.action_cooldown_sec)
        ),
        pinch_distance_threshold=float(
            gest_raw.get(
                "pinch_distance_threshold", gesture_defaults.pinch_distance_threshold
            )
        ),
        pinch_wheel_distance_threshold=float(
            gest_raw.get(
                "pinch_wheel_distance_threshold",
                gesture_defaults.pinch_wheel_distance_threshold,
            )
        ),
        pinch_cooldown_sec=float(
            gest_raw.get("pinch_cooldown_sec", gesture_defaults.pinch_cooldown_sec)
        ),
        pose_hold_duration_sec=float(
            gest_raw.get(
                "pose_hold_duration_sec", gesture_defaults.pose_hold_duration_sec
            )
        ),
        pose_cooldown_sec=float(
            gest_raw.get("pose_cooldown_sec", gesture_defaults.pose_cooldown_sec)
        ),
        dropout_grace_frames=int(
            gest_raw.get("dropout_grace_frames", gesture_defaults.dropout_grace_frames)
        ),
    )
    actions = ActionConfig(
        backend=str(act_raw.get("backend", action_defaults.backend)),
        volume_step=int(act_raw.get("volume_step", action_defaults.volume_step)),
        brightness_step=int(
            act_raw.get("brightness_step", action_defaults.brightness_step)
        ),
        custom=_parse_custom_actions(act_raw.get("custom")),
    )
    bindings = _parse_bindings(bind_raw)
    profiles = _parse_profiles(prof_raw)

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
