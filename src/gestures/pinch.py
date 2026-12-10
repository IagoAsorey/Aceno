"""Pinch family gesture recognizers (static pinch, pinch_wheel, and pinch_swipe)."""

from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Any, Callable, Optional

from src.config.writer import normalize_fingers
from src.core.types import GestureEvent, HandData
from src.gestures.base import BaseGesture
from src.gestures.movements import (
    SwipeMovementTracker,
    WheelMovementTracker,
)
from src.gestures.poses import (
    compute_group_angle,
    is_exact_pinch,
    is_palm_visible,
    pinch_group_max_distance,
)


@dataclass(slots=True)
class _PinchState:
    """Internal per-hand state for release-if-stationary (click-vs-drag) pinch detection."""

    is_pinched: bool = False
    cancelled: bool = False
    pinch_frames: int = 0
    pinch_start_ts: float = 0.0
    anchor_x: float = 0.0
    anchor_y: float = 0.0
    anchor_angle: float = 0.0
    prev_wrist_x: Optional[float] = None
    prev_wrist_y: Optional[float] = None
    last_trigger_ts: float = -math.inf


class PinchGesture(BaseGesture):
    """Recognizes tapping an exact set of fingertips together without moving or rotating the hand.

    Uses release-if-stationary (click-vs-drag) semantics plus entry motion-gating:
    - Stationary taps held briefly and released emit `"pinch"` on release.
    - Translating or rotating into `pinch_swipe` / `pinch_wheel`, adding an extra finger,
      or moving fast into contact cancels the pending static pinch cleanly.
    """

    def __init__(
        self,
        fingers: Any = (1, 1, 0, 0, 0),
        distance_threshold: float = 0.05,
        cooldown_sec: float = 0.5,
        max_move_distance: float = 0.03,
        max_rotation_rad: float = 0.22,
        min_pinch_frames: int = 2,
        max_hold_sec: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.fingers: tuple[str, ...] = normalize_fingers(fingers)
        self.distance_threshold = distance_threshold
        self.release_threshold = distance_threshold * 1.4
        self.cooldown_sec = cooldown_sec
        self.max_move_distance = max_move_distance
        self.max_rotation_rad = max_rotation_rad
        self.min_pinch_frames = max(1, min_pinch_frames)
        self.max_hold_sec = max_hold_sec
        self._clock = clock
        self._states: dict[str, _PinchState] = {
            "Right": _PinchState(),
            "Left": _PinchState(),
        }

    def reset(self, hand_label: str) -> None:
        """Resets pinch tracking state when a hand leaves the frame."""
        if state := self._states.get(hand_label):
            state.is_pinched = False
            state.cancelled = False
            state.pinch_frames = 0
            state.prev_wrist_x = None
            state.prev_wrist_y = None

    def update(self, hand: HandData) -> tuple[bool, Optional[GestureEvent]]:
        """Evaluates exact multi-finger pinch pose and emits 'pinch' on stationary release."""
        state = self._states.get(hand.label)
        if state is None or not hand.landmarks:
            return False, None

        wrist = hand.landmarks[0]
        prev_x, prev_y = state.prev_wrist_x, state.prev_wrist_y
        state.prev_wrist_x = wrist.x
        state.prev_wrist_y = wrist.y

        dist_thresh = self.distance_threshold * hand.scale
        rel_thresh = self.release_threshold * hand.scale
        move_thresh = self.max_move_distance * hand.scale
        now = self._clock()

        if state.is_pinched:
            # Release triggers only if the pinch stayed exact, stationary, and within hold bounds.
            if pinch_group_max_distance(hand.landmarks, self.fingers) > rel_thresh:
                was_cancelled = state.cancelled
                frames_held = state.pinch_frames
                held_sec = now - state.pinch_start_ts

                state.is_pinched = False
                state.cancelled = False
                state.pinch_frames = 0

                if (
                    was_cancelled
                    or frames_held < self.min_pinch_frames
                    or held_sec > self.max_hold_sec
                    or not is_palm_visible(hand.landmarks, hand.label)
                    or (now - state.last_trigger_ts) < self.cooldown_sec
                ):
                    return False, None

                state.last_trigger_ts = now
                return False, GestureEvent(
                    hand_label=hand.label, name="pinch", fingers=self.fingers
                )

            if not is_exact_pinch(
                hand.landmarks, hand.label, self.fingers, rel_thresh
            ):
                state.cancelled = True
                return False, None

            if not state.cancelled:
                moved = (
                    math.hypot(wrist.x - state.anchor_x, wrist.y - state.anchor_y)
                    > move_thresh
                )
                angle = compute_group_angle(hand.landmarks, self.fingers)
                rotated = (
                    abs(
                        math.atan2(
                            math.sin(angle - state.anchor_angle),
                            math.cos(angle - state.anchor_angle),
                        )
                    )
                    > self.max_rotation_rad
                )
                if moved or rotated or (now - state.pinch_start_ts) > self.max_hold_sec:
                    state.cancelled = True
                else:
                    state.pinch_frames += 1

            return (not state.cancelled), None

        if not is_exact_pinch(
            hand.landmarks, hand.label, self.fingers, dist_thresh
        ):
            return False, None

        # Entry motion gate: do not arm static pinch if hand is already translating rapidly.
        if (
            prev_x is not None
            and prev_y is not None
            and math.hypot(wrist.x - prev_x, wrist.y - prev_y) > move_thresh
        ):
            return False, None

        state.is_pinched = True
        state.cancelled = False
        state.pinch_frames = 1
        state.pinch_start_ts = now
        state.anchor_x = wrist.x
        state.anchor_y = wrist.y
        state.anchor_angle = compute_group_angle(hand.landmarks, self.fingers)
        return True, None


@dataclass(slots=True)
class _ArbiterHandState:
    """Per-hand mutual-exclusion state shared between pinch_wheel and pinch_swipe."""

    active_mode: Optional[str] = None
    lock_until_ts: float = -math.inf
    ref_x: Optional[float] = None
    ref_y: Optional[float] = None
    ref_angle: Optional[float] = None
    generation: int = 0


class PinchMotionArbiter:
    """Coordinates pinch_wheel and pinch_swipe sharing the same fingers on a hand.

    Prevents accidental cross-triggers caused by natural wrist arc/drift while allowing
    seamless switching between wheel and swipe without releasing the pinch after a brief pause.
    """

    def __init__(
        self,
        wheel_entry_threshold: float,
        swipe_ref_threshold: float,
        swipe_axis: Optional[str] = None,
        enabled_hands: frozenset[str] = frozenset({"Right", "Left"}),
        idle_release_sec: float = 0.40,
        wheel_max_swipe_ratio: float = 0.70,
        swipe_max_wheel_ratio: float = 0.85,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.wheel_entry_threshold = wheel_entry_threshold
        self.swipe_ref_threshold = swipe_ref_threshold
        self.swipe_axis = swipe_axis
        self.enabled_hands = enabled_hands
        self.idle_release_sec = idle_release_sec
        self.wheel_max_swipe_ratio = wheel_max_swipe_ratio
        self.swipe_max_wheel_ratio = swipe_max_wheel_ratio
        self._clock = clock
        self._states: dict[str, _ArbiterHandState] = {
            "Right": _ArbiterHandState(),
            "Left": _ArbiterHandState(),
        }

    def is_enabled(self, hand_label: str) -> bool:
        """Returns True if arbitration is active for `hand_label`."""
        return hand_label in self.enabled_hands

    def reset(self, hand_label: str) -> None:
        """Clears active lock and reference anchors when `hand_label` releases or leaves."""
        if state := self._states.get(hand_label):
            state.active_mode = None
            state.lock_until_ts = -math.inf
            state.ref_x = None
            state.ref_y = None
            state.ref_angle = None

    def observe(
        self, hand_label: str, x: float, y: float, angle: float
    ) -> tuple[Optional[str], int]:
        """Advances arbiter timeout state and returns `(active_mode, generation)`."""
        state = self._states.get(hand_label)
        if state is None:
            return None, 0

        now = self._clock()
        if state.active_mode is not None and now >= state.lock_until_ts:
            state.active_mode = None
            state.generation += 1
            state.ref_x = x
            state.ref_y = y
            state.ref_angle = angle
        elif state.ref_x is None:
            state.ref_x = x
            state.ref_y = y
            state.ref_angle = angle
        return state.active_mode, state.generation

    def can_claim_wheel(self, hand_label: str, x: float, y: float, scale: float) -> bool:
        """Allows wheel startup only when lateral swipe progress is not dominant."""
        state = self._states.get(hand_label)
        if state is None or state.ref_x is None or state.ref_y is None:
            return True
        dx = abs(state.ref_x - x)
        dy = abs(state.ref_y - y)
        if self.swipe_axis == "horizontal":
            disp = dx
        elif self.swipe_axis == "vertical":
            disp = dy
        else:
            disp = max(dx, dy)
        denom = max(self.swipe_ref_threshold * scale, 1e-6)
        return (disp / denom) < self.wheel_max_swipe_ratio

    def can_claim_swipe(self, hand_label: str, angle: float) -> bool:
        """Allows swipe startup only when angular rotation progress is not dominant."""
        state = self._states.get(hand_label)
        if state is None or state.ref_angle is None:
            return True
        delta_angle = abs(
            math.atan2(
                math.sin(angle - state.ref_angle),
                math.cos(angle - state.ref_angle),
            )
        )
        denom = max(self.wheel_entry_threshold, 1e-6)
        return (delta_angle / denom) < self.swipe_max_wheel_ratio

    def claim(self, mode: str, hand_label: str) -> None:
        """Locks `hand_label` to `mode` ('wheel' or 'swipe') until `idle_release_sec` elapses."""
        if state := self._states.get(hand_label):
            state.active_mode = mode
            state.lock_until_ts = self._clock() + self.idle_release_sec


class PinchWheelGesture(BaseGesture):
    """Recognizes rotating the hand like a knob while pinching an exact set of fingers.

    Emits:
        - "pinch_wheel_right": when rotating clockwise (to the right) by at least angle_threshold.
        - "pinch_wheel_left": when rotating counter-clockwise (to the left) by at least angle_threshold.
    """

    def __init__(
        self,
        fingers: Any = (1, 1, 1, 0, 0),
        distance_threshold: float = 0.065,
        angle_threshold: float = 0.26,
        cooldown_sec: float = 0.12,
        grace_frames: int = 3,
        target_hand: Optional[str] = None,
        arbiter: Optional[PinchMotionArbiter] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.fingers: tuple[str, ...] = normalize_fingers(fingers)
        self.distance_threshold = distance_threshold
        self.target_hand = target_hand
        self._clock = clock
        self._arbiter = arbiter
        self._arbiter_gen: dict[str, int] = {"Right": -1, "Left": -1}
        self._tracker = WheelMovementTracker(
            prefix="pinch",
            angle_threshold=angle_threshold,
            cooldown_sec=cooldown_sec,
            grace_frames=grace_frames,
            clock=clock,
        )

    @property
    def angle_threshold(self) -> float:
        """Returns configured rotary step threshold in radians."""
        return self._tracker.angle_threshold

    def set_arbiter(self, arbiter: Optional[PinchMotionArbiter]) -> None:
        """Attaches or replaces the shared pinch-vs-swipe arbiter."""
        self._arbiter = arbiter
        self._arbiter_gen = {"Right": -1, "Left": -1}

    def reset(self, hand_label: str) -> None:
        """Resets the angular anchor when a hand leaves the frame."""
        self._tracker.reset(hand_label)
        self._arbiter_gen[hand_label] = -1
        if self._arbiter is not None and self._arbiter.is_enabled(hand_label):
            self._arbiter.reset(hand_label)

    def update(self, hand: HandData) -> tuple[bool, Optional[GestureEvent]]:
        """Evaluates the exact pinch pose and angular rotation for a detected hand."""
        if self.target_hand is not None and hand.label != self.target_hand:
            return False, None
        if not hand.landmarks:
            self.reset(hand.label)
            return False, None

        dist_thresh = self.distance_threshold * hand.scale
        is_active = is_exact_pinch(
            hand.landmarks, hand.label, self.fingers, dist_thresh
        )
        arbiter = (
            self._arbiter
            if self._arbiter is not None and self._arbiter.is_enabled(hand.label)
            else None
        )
        if not is_active:
            self._tracker.evaluate(hand.label, False, 0.0)
            if arbiter is not None and not self._tracker.is_anchored(hand.label):
                arbiter.reset(hand.label)
                self._arbiter_gen[hand.label] = -1
            return False, None

        current_angle = compute_group_angle(hand.landmarks, self.fingers)
        threshold_override: Optional[float] = None
        if arbiter is not None:
            wrist = hand.landmarks[0]
            mode, gen = arbiter.observe(hand.label, wrist.x, wrist.y, current_angle)
            if mode == "swipe":
                self._tracker.reanchor(hand.label, current_angle)
                self._arbiter_gen[hand.label] = gen
                return True, None
            if self._arbiter_gen.get(hand.label, -1) != gen:
                self._tracker.reanchor(hand.label, current_angle)
                self._arbiter_gen[hand.label] = gen
                return True, None
            if mode is None:
                if not arbiter.can_claim_wheel(hand.label, wrist.x, wrist.y, hand.scale):
                    return True, None
                threshold_override = arbiter.wheel_entry_threshold

        gesture_name = self._tracker.evaluate(
            hand.label, is_active, current_angle, threshold_override=threshold_override
        )
        if gesture_name is not None and arbiter is not None:
            arbiter.claim("wheel", hand.label)
        event = (
            GestureEvent(hand_label=hand.label, name=gesture_name, fingers=self.fingers)
            if gesture_name is not None
            else None
        )
        return True, event


class PinchSwipeGesture(BaseGesture):
    """Recognizes 4-directional swipes while holding an exact multi-finger pinch.

    Emits:
        - "pinch_swipe_right", "pinch_swipe_left", "pinch_swipe_up", "pinch_swipe_down"
    """

    def __init__(
        self,
        fingers: Any = (1, 1, 0, 0, 0),
        distance_threshold: float = 0.065,
        step_threshold: float = 0.035,
        cooldown_sec: float = 0.12,
        grace_frames: int = 3,
        axis: Optional[str] = None,
        target_hand: Optional[str] = None,
        arbiter: Optional[PinchMotionArbiter] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.fingers: tuple[str, ...] = normalize_fingers(fingers)
        self.distance_threshold = distance_threshold
        self.target_hand = target_hand
        self._clock = clock
        self._arbiter = arbiter
        self._arbiter_gen: dict[str, int] = {"Right": -1, "Left": -1}
        self._tracker = SwipeMovementTracker(
            prefix="pinch",
            step_threshold=step_threshold,
            cooldown_sec=cooldown_sec,
            grace_frames=grace_frames,
            axis=axis,
            clock=clock,
        )

    @property
    def step_threshold(self) -> float:
        """Returns configured 2D swipe step threshold."""
        return self._tracker.step_threshold

    @property
    def axis(self) -> Optional[str]:
        """Returns configured swipe axis ('horizontal', 'vertical', or None)."""
        return self._tracker.axis

    def set_arbiter(self, arbiter: Optional[PinchMotionArbiter]) -> None:
        """Attaches or replaces the shared pinch-vs-swipe arbiter."""
        self._arbiter = arbiter
        self._arbiter_gen = {"Right": -1, "Left": -1}

    def reset(self, hand_label: str) -> None:
        """Resets the 2D swipe anchor when a hand leaves the frame."""
        self._tracker.reset(hand_label)
        self._arbiter_gen[hand_label] = -1
        if self._arbiter is not None and self._arbiter.is_enabled(hand_label):
            self._arbiter.reset(hand_label)

    def update(self, hand: HandData) -> tuple[bool, Optional[GestureEvent]]:
        """Evaluates the exact pinch pose and 2D swipe movement for a detected hand."""
        if self.target_hand is not None and hand.label != self.target_hand:
            return False, None
        if not hand.landmarks:
            self.reset(hand.label)
            return False, None

        dist_thresh = self.distance_threshold * hand.scale
        is_active = is_exact_pinch(
            hand.landmarks, hand.label, self.fingers, dist_thresh
        )
        current_x = hand.landmarks[0].x
        current_y = hand.landmarks[0].y
        arbiter = (
            self._arbiter
            if self._arbiter is not None and self._arbiter.is_enabled(hand.label)
            else None
        )
        if not is_active:
            self._tracker.evaluate(
                hand.label, False, current_x, current_y, scale=hand.scale
            )
            if arbiter is not None and not self._tracker.is_anchored(hand.label):
                arbiter.reset(hand.label)
                self._arbiter_gen[hand.label] = -1
            return False, None

        if arbiter is not None:
            current_angle = compute_group_angle(hand.landmarks, self.fingers)
            mode, gen = arbiter.observe(hand.label, current_x, current_y, current_angle)
            if mode == "wheel":
                self._tracker.reanchor(hand.label, current_x, current_y)
                self._arbiter_gen[hand.label] = gen
                return True, None
            if self._arbiter_gen.get(hand.label, -1) != gen:
                self._tracker.reanchor(hand.label, current_x, current_y)
                self._arbiter_gen[hand.label] = gen
                return True, None
            if mode is None and not arbiter.can_claim_swipe(hand.label, current_angle):
                return True, None

        gesture_name = self._tracker.evaluate(
            hand.label, is_active, current_x, current_y, scale=hand.scale
        )
        if gesture_name is not None and arbiter is not None:
            arbiter.claim("swipe", hand.label)
        event = (
            GestureEvent(hand_label=hand.label, name=gesture_name, fingers=self.fingers)
            if gesture_name is not None
            else None
        )
        return True, event
