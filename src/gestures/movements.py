"""Reusable movement trackers (static hold, rotary wheel, and 4-way swipe)."""

from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Callable, Optional


@dataclass(slots=True)
class _HoldState:
    """Per-hand state for one-shot static pose/pinch triggers."""

    active_since: Optional[float] = None
    has_triggered: bool = False
    last_trigger_ts: float = -math.inf
    inactive_frames: int = 0


class HoldTriggerTracker:
    """Emits a one-shot event when a pose is held for `hold_sec` and requires release to re-arm."""

    def __init__(
        self,
        event_name: str,
        hold_sec: float = 0.0,
        cooldown_sec: float = 0.5,
        grace_frames: int = 3,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.event_name = event_name
        self.hold_sec = hold_sec
        self.cooldown_sec = cooldown_sec
        self.grace_frames = max(0, grace_frames)
        self._clock = clock
        self._states: dict[str, _HoldState] = {
            "Right": _HoldState(),
            "Left": _HoldState(),
        }

    def reset(self, hand_label: str) -> None:
        """Resets hold state for the specified hand."""
        if state := self._states.get(hand_label):
            state.active_since = None
            state.has_triggered = False
            state.inactive_frames = 0

    def evaluate(self, hand_label: str, is_active: bool) -> Optional[str]:
        """Evaluates hold duration and returns `event_name` once per activation."""
        state = self._states.get(hand_label)
        if state is None:
            return None

        if not is_active:
            state.inactive_frames += 1
            if state.inactive_frames > self.grace_frames:
                state.active_since = None
                state.has_triggered = False
            return None

        state.inactive_frames = 0
        now = self._clock()
        if state.active_since is None:
            state.active_since = now

        if state.has_triggered:
            return None

        if (now - state.active_since) < self.hold_sec:
            return None

        state.has_triggered = True
        if (now - state.last_trigger_ts) < self.cooldown_sec:
            return None

        state.last_trigger_ts = now
        return self.event_name


@dataclass(slots=True)
class _WheelState:
    """Per-hand state for rotary wheel tracking."""

    anchor_angle: Optional[float] = None
    last_trigger_ts: float = -math.inf
    inactive_frames: int = 0


class WheelMovementTracker:
    """Tracks angular rotation and emits '<prefix>_wheel_right' or '<prefix>_wheel_left'."""

    def __init__(
        self,
        prefix: str,
        angle_threshold: float = 0.26,
        cooldown_sec: float = 0.12,
        grace_frames: int = 3,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.prefix = prefix
        self.angle_threshold = angle_threshold
        self.cooldown_sec = cooldown_sec
        self.grace_frames = max(0, grace_frames)
        self._clock = clock
        self._tracks: dict[str, _WheelState] = {
            "Right": _WheelState(),
            "Left": _WheelState(),
        }

    def reset(self, hand_label: str) -> None:
        """Resets angular anchor for the specified hand."""
        if track := self._tracks.get(hand_label):
            track.anchor_angle = None
            track.inactive_frames = 0

    def is_anchored(self, hand_label: str) -> bool:
        """Returns True if an angular anchor is currently set for `hand_label`."""
        track = self._tracks.get(hand_label)
        return track is not None and track.anchor_angle is not None

    def reanchor(self, hand_label: str, current_angle: float) -> None:
        """Resets the angular anchor to `current_angle` without emitting an event."""
        if track := self._tracks.get(hand_label):
            track.anchor_angle = current_angle
            track.inactive_frames = 0

    def evaluate(
        self,
        hand_label: str,
        is_active: bool,
        current_angle: float,
        threshold_override: Optional[float] = None,
    ) -> Optional[str]:
        """Evaluates angular displacement and returns '<prefix>_wheel_right', '<prefix>_wheel_left', or None."""
        track = self._tracks.get(hand_label)
        if track is None:
            return None

        if not is_active:
            track.inactive_frames += 1
            if track.inactive_frames > self.grace_frames:
                track.anchor_angle = None
            return None

        track.inactive_frames = 0
        if track.anchor_angle is None:
            track.anchor_angle = current_angle
            return None

        effective_threshold = (
            threshold_override if threshold_override is not None else self.angle_threshold
        )
        delta_angle = math.atan2(
            math.sin(current_angle - track.anchor_angle),
            math.cos(current_angle - track.anchor_angle),
        )
        if abs(delta_angle) < effective_threshold:
            return None

        now = self._clock()
        if (now - track.last_trigger_ts) < self.cooldown_sec:
            return None

        track.anchor_angle = current_angle
        track.last_trigger_ts = now
        direction = "right" if delta_angle > 0 else "left"
        return f"{self.prefix}_wheel_{direction}"


@dataclass(slots=True)
class _SwipeState:
    """Per-hand state for 2D anchor-based swipe tracking."""

    anchor_x: Optional[float] = None
    anchor_y: Optional[float] = None
    last_trigger_ts: float = -math.inf
    inactive_frames: int = 0


class SwipeMovementTracker:
    """Tracks 2D displacement and emits '<prefix>_swipe_up/down/left/right'."""

    def __init__(
        self,
        prefix: str,
        step_threshold: float = 0.035,
        cooldown_sec: float = 0.12,
        grace_frames: int = 3,
        axis: Optional[str] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if axis not in (None, "horizontal", "vertical"):
            raise ValueError(
                f"Swipe axis must be None, 'horizontal', or 'vertical', got {axis!r}"
            )
        self.prefix = prefix
        self.step_threshold = step_threshold
        self.cooldown_sec = cooldown_sec
        self.grace_frames = max(0, grace_frames)
        self.axis = axis
        self._clock = clock
        self._tracks: dict[str, _SwipeState] = {
            "Right": _SwipeState(),
            "Left": _SwipeState(),
        }

    def reset(self, hand_label: str) -> None:
        """Resets 2D swipe anchor for the specified hand."""
        if track := self._tracks.get(hand_label):
            track.anchor_x = None
            track.anchor_y = None
            track.inactive_frames = 0

    def is_anchored(self, hand_label: str) -> bool:
        """Returns True if a 2D displacement anchor is currently set for `hand_label`."""
        track = self._tracks.get(hand_label)
        return track is not None and track.anchor_x is not None and track.anchor_y is not None

    def reanchor(self, hand_label: str, current_x: float, current_y: float) -> None:
        """Resets the 2D swipe anchor to `(current_x, current_y)` without emitting an event."""
        if track := self._tracks.get(hand_label):
            track.anchor_x = current_x
            track.anchor_y = current_y
            track.inactive_frames = 0

    def evaluate(
        self,
        hand_label: str,
        is_active: bool,
        current_x: float,
        current_y: float,
        scale: float = 1.0,
    ) -> Optional[str]:
        """Evaluates 2D displacement and returns '<prefix>_swipe_up/down/left/right' or None."""
        track = self._tracks.get(hand_label)
        if track is None:
            return None

        if not is_active:
            track.inactive_frames += 1
            if track.inactive_frames > self.grace_frames:
                track.anchor_x = None
                track.anchor_y = None
            return None

        track.inactive_frames = 0
        if track.anchor_x is None or track.anchor_y is None:
            track.anchor_x = current_x
            track.anchor_y = current_y
            return None

        # In the unflipped camera frame:
        # - Moving to the user's physical right decreases X -> delta_x > 0
        # - Moving upward decreases Y -> delta_y > 0
        delta_x = track.anchor_x - current_x
        delta_y = track.anchor_y - current_y
        effective_threshold = self.step_threshold * scale

        if self.axis == "horizontal":
            if abs(delta_x) < effective_threshold:
                return None
            direction = "right" if delta_x > 0 else "left"
        elif self.axis == "vertical":
            if abs(delta_y) < effective_threshold:
                return None
            direction = "up" if delta_y > 0 else "down"
        else:
            if max(abs(delta_x), abs(delta_y)) < effective_threshold:
                return None
            if abs(delta_x) >= abs(delta_y):
                direction = "right" if delta_x > 0 else "left"
            else:
                direction = "up" if delta_y > 0 else "down"

        now = self._clock()
        if (now - track.last_trigger_ts) < self.cooldown_sec:
            return None

        track.anchor_x = current_x
        track.anchor_y = current_y
        track.last_trigger_ts = now
        return f"{self.prefix}_swipe_{direction}"
