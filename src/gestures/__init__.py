"""Modular gesture recognizers package."""

from src.gestures.base import BaseGesture
from src.gestures.movements import (
    HoldTriggerTracker,
    SwipeMovementTracker,
    WheelMovementTracker,
)
from src.gestures.pinch import (
    PinchGesture,
    PinchSwipeGesture,
    PinchWheelGesture,
)
from src.gestures.pose import (
    PoseGesture,
    PoseSwipeGesture,
    PoseWheelGesture,
)
from src.gestures.poses import (
    FINGER_NAMES,
    FINGER_PIPS,
    FINGER_TIPS,
    compute_group_angle,
    is_exact_extended_pose,
    is_exact_pinch,
    is_finger_extended,
    is_palm_visible,
    is_pinch,
    normalize_fingers,
    pinch_distance,
    pinch_group_max_distance,
)
from src.gestures.registry import GestureFactory, GestureRegistry, GestureSpec

__all__ = [
    "BaseGesture",
    "FINGER_NAMES",
    "FINGER_PIPS",
    "FINGER_TIPS",
    "GestureFactory",
    "GestureRegistry",
    "GestureSpec",
    "HoldTriggerTracker",
    "PinchGesture",
    "PinchSwipeGesture",
    "PinchWheelGesture",
    "PoseGesture",
    "PoseSwipeGesture",
    "PoseWheelGesture",
    "SwipeMovementTracker",
    "WheelMovementTracker",
    "compute_group_angle",
    "is_exact_extended_pose",
    "is_exact_pinch",
    "is_finger_extended",
    "is_palm_visible",
    "is_pinch",
    "normalize_fingers",
    "pinch_distance",
    "pinch_group_max_distance",
]
