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


def normalize_fingers(fingers: Any) -> tuple[str, ...]:
    """Validates and normalizes finger configuration into a canonical tuple.

    Supports:
      - Binary arrays/lists, e.g. [1, 1, 0, 0, 0] (thumb, index, middle, ring, pinky).
      - Sequence of names, e.g. ("thumb", "index") or ["thumb", "middle"].
    """
    if (
        isinstance(fingers, (list, tuple))
        and fingers
        and all(isinstance(x, (int, bool)) for x in fingers)
    ):
        if len(fingers) != 5:
            raise ValueError(
                f"Binary finger array must have exactly 5 elements [thumb, index, middle, ring, pinky], got {fingers}"
            )
        return tuple(name for name, active in zip(FINGER_NAMES, fingers) if active)

    cleaned = {str(f).strip().lower() for f in fingers}
    unknown = cleaned - set(FINGER_NAMES)
    if unknown:
        raise ValueError(
            f"Unknown finger name(s): {sorted(unknown)}. "
            f"Valid fingers are: {list(FINGER_NAMES)}"
        )
    return tuple(f for f in FINGER_NAMES if f in cleaned)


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
    wrist_y: float = 0.0
    scale: float = 1.0


@dataclass(slots=True)
class FrameData:
    """Video frame container passed from camera source through frame processing."""

    bgr: Any
    rgb: Any = None
    timestamp_ms: int = 0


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
    color: tuple[int, int, int] = (0, 255, 0)
    timestamp: float = 0.0


@dataclass(slots=True)
class FrameSnapshot:
    """Immutable view of frame state passed to UI visualizers."""

    frame_bgr: Any
    hands: tuple[HandData, ...]
    active_hands: frozenset[str] = field(default_factory=frozenset)
    feedback: dict[str, ActionFeedback] = field(default_factory=dict)
    hud_feedback_duration_sec: float = 0.4
