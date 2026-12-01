"""Extended-finger pose family gesture recognizers (static pose, pose_wheel, and pose_swipe)."""

from __future__ import annotations

from typing import Any, Optional

from src.core.types import GestureEvent, HandData
from src.gestures.base import BaseGesture
from src.gestures.movements import (
    HoldTriggerTracker,
    SwipeMovementTracker,
    WheelMovementTracker,
)
from src.gestures.poses import (
    compute_group_angle,
    is_exact_extended_pose,
    normalize_fingers,
)


class PoseGesture(BaseGesture):
    """Recognizes holding an exact combination of extended/folded fingers.

    Emits:
        - "pose": once after holding the exact finger pose for `hold_sec`.
          Requires changing the pose before triggering again.
    """

    def __init__(
        self,
        fingers: Any = (0, 1, 0, 0, 0),
        hold_sec: float = 0.15,
        cooldown_sec: float = 0.5,
        pinch_exclusion_threshold: float = 0.05,
        grace_frames: int = 3,
    ) -> None:
        self.fingers: tuple[str, ...] = normalize_fingers(fingers)
        self.pinch_exclusion_threshold = pinch_exclusion_threshold
        self._tracker = HoldTriggerTracker(
            event_name="pose",
            hold_sec=hold_sec,
            cooldown_sec=cooldown_sec,
            grace_frames=grace_frames,
        )

    def reset(self, hand_label: str) -> None:
        """Resets hold state when a hand leaves the frame."""
        self._tracker.reset(hand_label)

    def update(self, hand: HandData) -> tuple[bool, Optional[GestureEvent]]:
        """Evaluates the exact extended-finger pose and hold confirmation."""
        if not hand.landmarks:
            self.reset(hand.label)
            return False, None

        is_active = is_exact_extended_pose(
            hand.landmarks,
            hand.label,
            self.fingers,
            pinch_exclusion_threshold=self.pinch_exclusion_threshold * hand.scale,
        )
        gesture_name = self._tracker.evaluate(hand.label, is_active)
        event = (
            GestureEvent(hand_label=hand.label, name=gesture_name, fingers=self.fingers)
            if gesture_name is not None
            else None
        )
        return is_active, event


class PoseWheelGesture(BaseGesture):
    """Recognizes rotating the hand like a knob while holding an exact extended-finger pose.

    Emits:
        - "pose_wheel_right": when rotating clockwise (to the right) by at least angle_threshold.
        - "pose_wheel_left": when rotating counter-clockwise (to the left) by at least angle_threshold.
    """

    def __init__(
        self,
        fingers: Any = (0, 1, 0, 0, 0),
        angle_threshold: float = 0.26,
        cooldown_sec: float = 0.12,
        pinch_exclusion_threshold: float = 0.05,
        grace_frames: int = 3,
        target_hand: Optional[str] = None,
    ) -> None:
        self.fingers: tuple[str, ...] = normalize_fingers(fingers)
        self.pinch_exclusion_threshold = pinch_exclusion_threshold
        self.target_hand = target_hand
        self._tracker = WheelMovementTracker(
            prefix="pose",
            angle_threshold=angle_threshold,
            cooldown_sec=cooldown_sec,
            grace_frames=grace_frames,
        )

    def reset(self, hand_label: str) -> None:
        """Resets the angular anchor when a hand leaves the frame."""
        self._tracker.reset(hand_label)

    def update(self, hand: HandData) -> tuple[bool, Optional[GestureEvent]]:
        """Evaluates the exact extended-finger pose and angular rotation for a hand."""
        if self.target_hand is not None and hand.label != self.target_hand:
            return False, None
        if not hand.landmarks:
            self.reset(hand.label)
            return False, None

        is_active = is_exact_extended_pose(
            hand.landmarks,
            hand.label,
            self.fingers,
            pinch_exclusion_threshold=self.pinch_exclusion_threshold * hand.scale,
        )
        if not is_active:
            self._tracker.evaluate(hand.label, False, 0.0)
            return False, None

        current_angle = compute_group_angle(hand.landmarks, self.fingers)
        gesture_name = self.evaluate(hand.label, is_active, current_angle)
        event = (
            GestureEvent(hand_label=hand.label, name=gesture_name, fingers=self.fingers)
            if gesture_name is not None
            else None
        )
        return True, event

    def evaluate(
        self, hand_label: str, is_active: bool, current_angle: float
    ) -> Optional[str]:
        """Evaluates angular displacement and returns 'pose_wheel_right', 'pose_wheel_left', or None."""
        return self._tracker.evaluate(hand_label, is_active, current_angle)


class PoseSwipeGesture(BaseGesture):
    """Recognizes 4-directional swipes (up, down, left, right) while holding an exact extended-finger pose.

    Emits:
        - "pose_swipe_right", "pose_swipe_left", "pose_swipe_up", "pose_swipe_down"
    """

    def __init__(
        self,
        fingers: Any = (0, 1, 0, 0, 0),
        step_threshold: float = 0.035,
        cooldown_sec: float = 0.12,
        pinch_exclusion_threshold: float = 0.05,
        grace_frames: int = 3,
        axis: Optional[str] = None,
        target_hand: Optional[str] = None,
    ) -> None:
        self.fingers: tuple[str, ...] = normalize_fingers(fingers)
        self.pinch_exclusion_threshold = pinch_exclusion_threshold
        self.target_hand = target_hand
        self._tracker = SwipeMovementTracker(
            prefix="pose",
            step_threshold=step_threshold,
            cooldown_sec=cooldown_sec,
            grace_frames=grace_frames,
            axis=axis,
        )

    def reset(self, hand_label: str) -> None:
        """Resets the 2D swipe anchor when a hand leaves the frame."""
        self._tracker.reset(hand_label)

    def update(self, hand: HandData) -> tuple[bool, Optional[GestureEvent]]:
        """Evaluates the exact extended-finger pose and 2D displacement for a hand."""
        if self.target_hand is not None and hand.label != self.target_hand:
            return False, None
        if not hand.landmarks:
            self.reset(hand.label)
            return False, None

        is_active = is_exact_extended_pose(
            hand.landmarks,
            hand.label,
            self.fingers,
            pinch_exclusion_threshold=self.pinch_exclusion_threshold * hand.scale,
        )
        current_x = hand.landmarks[0].x
        current_y = hand.landmarks[0].y
        gesture_name = self.evaluate(
            hand.label, is_active, current_x, current_y, scale=hand.scale
        )
        event = (
            GestureEvent(hand_label=hand.label, name=gesture_name, fingers=self.fingers)
            if gesture_name is not None
            else None
        )
        return is_active, event

    def evaluate(
        self,
        hand_label: str,
        is_active: bool,
        current_x: float,
        current_y: float,
        scale: float = 1.0,
    ) -> Optional[str]:
        """Evaluates 2D movement and returns 'pose_swipe_up/down/left/right' or None."""
        return self._tracker.evaluate(
            hand_label, is_active, current_x, current_y, scale=scale
        )
