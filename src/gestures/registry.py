"""Dynamic registry mapping configured gesture names to recognizer factories."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Optional, Sequence

from src.config.schema import BindingRule, GestureConfig
from src.core.types import AXIS_GESTURES
from src.gestures.base import BaseGesture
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
from src.gestures.poses import normalize_fingers

GestureFactory = Callable[[tuple[str, ...], GestureConfig], BaseGesture]


@dataclass(frozen=True, slots=True)
class GestureSpec:
    """Metadata and factory for a registered gesture family/movement type."""

    key: str
    event_names: tuple[str, ...]
    default_fingers: tuple[str, ...]
    factory: GestureFactory


class GestureRegistry:
    """Registry that instantiates gesture recognizers declaratively from binding rules."""

    def __init__(self, register_defaults: bool = True) -> None:
        self._specs: dict[str, GestureSpec] = {}
        self._event_to_key: dict[str, str] = {}
        if register_defaults:
            self._register_defaults()

    def register(
        self,
        key: str,
        event_names: Sequence[str],
        default_fingers: Sequence[str],
        factory: GestureFactory,
    ) -> None:
        """Registers a gesture recognizer specification and its emitted event names."""
        norm_default = normalize_fingers(list(default_fingers)) if default_fingers else ()
        spec = GestureSpec(
            key=key,
            event_names=tuple(event_names),
            default_fingers=norm_default,
            factory=factory,
        )
        self._specs[key] = spec
        for ev in spec.event_names:
            self._event_to_key[ev] = key

    def _register_defaults(self) -> None:
        """Registers the built-in pinch and pose gesture families."""
        self.register(
            key="pinch_wheel",
            event_names=("pinch_wheel_right", "pinch_wheel_left"),
            default_fingers=("thumb", "index", "middle"),
            factory=lambda fingers, cfg: PinchWheelGesture(
                fingers=fingers,
                distance_threshold=cfg.pinch_wheel_distance_threshold,
                angle_threshold=cfg.wheel_angle_threshold,
                cooldown_sec=cfg.action_cooldown_sec,
                grace_frames=cfg.dropout_grace_frames,
            ),
        )
        self.register(
            key="pinch_swipe",
            event_names=(
                "pinch_swipe_up",
                "pinch_swipe_down",
                "pinch_swipe_left",
                "pinch_swipe_right",
            ),
            default_fingers=("thumb", "index"),
            factory=lambda fingers, cfg: PinchSwipeGesture(
                fingers=fingers,
                distance_threshold=cfg.pinch_wheel_distance_threshold,
                step_threshold=cfg.swipe_step_threshold,
                cooldown_sec=cfg.action_cooldown_sec,
                grace_frames=cfg.dropout_grace_frames,
            ),
        )
        self.register(
            key="pinch",
            event_names=("pinch",),
            default_fingers=("thumb", "index"),
            factory=lambda fingers, cfg: PinchGesture(
                fingers=fingers,
                distance_threshold=cfg.pinch_distance_threshold,
                cooldown_sec=cfg.pinch_cooldown_sec,
            ),
        )
        self.register(
            key="pose_wheel",
            event_names=("pose_wheel_right", "pose_wheel_left"),
            default_fingers=("index",),
            factory=lambda fingers, cfg: PoseWheelGesture(
                fingers=fingers,
                angle_threshold=cfg.wheel_angle_threshold,
                cooldown_sec=cfg.action_cooldown_sec,
                pinch_exclusion_threshold=cfg.pinch_distance_threshold,
                grace_frames=cfg.dropout_grace_frames,
            ),
        )
        self.register(
            key="pose_swipe",
            event_names=(
                "pose_swipe_up",
                "pose_swipe_down",
                "pose_swipe_left",
                "pose_swipe_right",
            ),
            default_fingers=("index",),
            factory=lambda fingers, cfg: PoseSwipeGesture(
                fingers=fingers,
                step_threshold=cfg.swipe_step_threshold,
                cooldown_sec=cfg.action_cooldown_sec,
                pinch_exclusion_threshold=cfg.pinch_distance_threshold,
                grace_frames=cfg.dropout_grace_frames,
            ),
        )
        self.register(
            key="pose",
            event_names=("pose",),
            default_fingers=("index",),
            factory=lambda fingers, cfg: PoseGesture(
                fingers=fingers,
                hold_sec=cfg.pose_hold_duration_sec,
                cooldown_sec=cfg.pose_cooldown_sec,
                pinch_exclusion_threshold=cfg.pinch_distance_threshold,
                grace_frames=cfg.dropout_grace_frames,
            ),
        )

    def build_for_bindings(
        self,
        bindings: dict[str, list[BindingRule]],
        gesture_cfg: Optional[GestureConfig] = None,
    ) -> list[BaseGesture]:
        """Deduplicates and instantiates recognizers required by the given binding rules."""
        cfg = gesture_cfg or GestureConfig()
        required: list[tuple[str, tuple[str, ...]]] = []

        for rules in bindings.values():
            for rule in rules:
                lookup_name = (
                    AXIS_GESTURES[rule.gesture][0]
                    if rule.gesture in AXIS_GESTURES
                    else rule.gesture
                )
                spec_key = self._event_to_key.get(lookup_name)
                if spec_key is None:
                    raise ValueError(f"Unknown gesture event name in bindings: '{rule.gesture}'")
                spec = self._specs[spec_key]
                fingers = rule.fingers if rule.fingers is not None else spec.default_fingers
                pair = (spec_key, fingers)
                if pair not in required:
                    required.append(pair)

        return [
            self._specs[spec_key].factory(fingers, cfg)
            for spec_key, fingers in required
        ]
