"""Shared pure-Python data contracts across all pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional

# Canonical finger order: index 0 = thumb .. 4 = pinky
FINGER_NAMES: tuple[str, ...] = ("thumb", "index", "middle", "ring", "pinky")

# Bidirectional axis gesture names mapped to (positive_event, negative_event)
AXIS_GESTURES: dict[str, tuple[str, str]] = {
    "pinch_wheel": ("pinch_wheel_right", "pinch_wheel_left"),
    "pose_wheel": ("pose_wheel_right", "pose_wheel_left"),
    "pinch_swipe_horizontal": ("pinch_swipe_right", "pinch_swipe_left"),
    "pinch_swipe_vertical": ("pinch_swipe_up", "pinch_swipe_down"),
    "pose_swipe_horizontal": ("pose_swipe_right", "pose_swipe_left"),
    "pose_swipe_vertical": ("pose_swipe_up", "pose_swipe_down"),
}


@dataclass(frozen=True, slots=True)
class Landmark:
    """Normalized 3D hand landmark coordinate."""

    x: float
    y: float
    z: float = 0.0


@dataclass(slots=True)
class HandData:
    """Normalized hand landmarks and metadata produced by a detector backend."""

    label: str  # "Right" or "Left"
    landmarks: tuple[Landmark, ...]
    scale: float = 1.0


@dataclass(slots=True)
class FrameData:
    """Video frame container passed from camera source through frame processing."""

    bgr: Any
    rgb: Any = None


@dataclass(frozen=True, slots=True)
class GestureEvent:
    """Discrete or continuous gesture event emitted by a gesture recognizer."""

    hand_label: str
    name: str
    fingers: Optional[tuple[str, ...]] = None


@dataclass(slots=True)
class ActionFeedback:
    """Visual feedback state for the latest action triggered on a hand."""

    text: str = ""
    timestamp: float = 0.0


@dataclass(slots=True)
class FrameSnapshot:
    """Immutable view of frame state passed to UI visualizers."""

    frame_bgr: Any
    hands: tuple[HandData, ...]
    active_hands: frozenset[str] = field(default_factory=frozenset)
    feedback: dict[str, ActionFeedback] = field(default_factory=dict)
    hud_feedback_duration_sec: float = 0.4
