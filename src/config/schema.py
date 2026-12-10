"""Typed configuration schema for Aceno."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from src.config.paths import (
    PROJECT_ROOT,
    get_default_config_path,
    get_default_model_path,
)

BASE_DIR = PROJECT_ROOT
DEFAULT_CONFIG_PATH = get_default_config_path()
VALID_CAMERA_BACKENDS: tuple[str, ...] = (
    "auto",
    "default",
    "v4l2",
    "dshow",
    "msmf",
    "avfoundation",
)
DEFAULT_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/"
    "hand_landmarker/hand_landmarker/float16/latest/hand_landmarker.task"
)
DEFAULT_MODEL_SHA256 = (
    "fbc2a30080c3c557093b5ddfc334698132eb341044ccee322ccf8bcf3607cde1"
)


@dataclass(slots=True)
class CameraConfig:
    """Video capture source settings."""

    index: int = 0
    width: int = 640
    height: int = 480
    fps: int = 30
    fourcc: str = "MJPG"
    buffer_size: int = 1
    backend: str = "auto"
    idle_fps: float = 5.0
    idle_timeout_sec: float = 10.0


@dataclass(slots=True)
class UIConfig:
    """Preview and HUD feedback settings."""

    show_preview: bool = True
    hud_feedback_duration_sec: float = 0.4


@dataclass(slots=True)
class DetectorConfig:
    """Hand landmark detector backend configuration."""

    backend: str = "mediapipe"
    model_path: Path = field(default_factory=get_default_model_path)
    model_url: str = DEFAULT_MODEL_URL
    max_num_hands: int = 2
    min_detection_confidence: float = 0.6
    min_presence_confidence: float = 0.6
    min_tracking_confidence: float = 0.6


@dataclass(slots=True)
class ProcessingConfig:
    """Image frame and landmark post-processing pipeline configuration."""

    frame_processors: tuple[str, ...] = (
        "resize",
        "inference_resize",
        "auto_gamma",
        "clahe",
    )
    landmark_processors: tuple[str, ...] = ("one_euro", "hand_scale")
    inference_width: int = 320
    inference_height: int = 240
    auto_gamma_target_luma: float = 115.0
    auto_gamma_low_luma_threshold: float = 85.0
    auto_gamma_min: float = 0.45
    auto_gamma_max: float = 1.0
    clahe_clip_limit: float = 2.0
    clahe_tile_grid_size: int = 8
    one_euro_min_cutoff: float = 2.0
    one_euro_beta: float = 20.0
    one_euro_d_cutoff: float = 1.0
    reference_palm_size: float = 0.18
    min_hand_scale: float = 0.4
    max_hand_scale: float = 2.5


@dataclass(slots=True)
class GestureConfig:
    """Thresholds and cooldowns for gesture recognizers."""

    swipe_step_threshold: float = 0.035
    wheel_angle_threshold: float = 0.26
    action_cooldown_sec: float = 0.12
    pinch_distance_threshold: float = 0.05
    pinch_wheel_distance_threshold: float = 0.065
    pinch_cooldown_sec: float = 0.5
    pose_hold_duration_sec: float = 0.15
    pose_cooldown_sec: float = 0.5
    dropout_grace_frames: int = 3


@dataclass(frozen=True, slots=True)
class CustomActionSpec:
    """User-defined CLI action declared in TOML under [actions.custom.<name>]."""

    command: tuple[str, ...]
    label: str = ""


@dataclass(slots=True)
class ActionConfig:
    """System action backend and step size configuration."""

    backend: str = "auto"
    volume_step: int = 10
    brightness_step: int = 10
    providers: dict[str, str] = field(default_factory=dict)
    custom: dict[str, CustomActionSpec] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class BindingRule:
    """Maps a gesture (and optional finger set) to an action name and tuning options."""

    gesture: str
    action: str
    fingers: Optional[tuple[str, ...]] = None
    invert: bool = False
    threshold: Optional[float] = None
    step: Optional[int] = None


@dataclass(slots=True)
class AppConfig:
    """Top-level application configuration."""

    camera: CameraConfig = field(default_factory=CameraConfig)
    ui: UIConfig = field(default_factory=UIConfig)
    detector: DetectorConfig = field(default_factory=DetectorConfig)
    processing: ProcessingConfig = field(default_factory=ProcessingConfig)
    gestures: GestureConfig = field(default_factory=GestureConfig)
    actions: ActionConfig = field(default_factory=ActionConfig)
    bindings: dict[str, list[BindingRule]] = field(default_factory=dict)
    profiles: dict[str, dict[str, list[BindingRule]]] = field(default_factory=dict)
