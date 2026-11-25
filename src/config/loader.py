"""TOML configuration loader and validator."""

from __future__ import annotations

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
            hand_rules.append(
                BindingRule(
                    gesture=gesture.strip(),
                    action=action.strip(),
                    fingers=fingers,
                )
            )
        parsed[str(hand_label)] = hand_rules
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
    ):
        base_sec = base_data.get(section)
        user_sec = override_data.get(section)
        if isinstance(base_sec, dict) and isinstance(user_sec, dict):
            merged[section] = {**base_sec, **user_sec}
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
    )
    bindings = _parse_bindings(bind_raw)

    return AppConfig(
        camera=camera,
        ui=ui,
        detector=detector,
        processing=processing,
        gestures=gestures,
        actions=actions,
        bindings=bindings,
    )
