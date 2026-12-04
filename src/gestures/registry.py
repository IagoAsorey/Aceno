"""Dynamic registry mapping configured gesture names to recognizer factories."""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType
from typing import Callable, Mapping, Optional, Sequence

from src.config.schema import BindingRule, GestureConfig
from src.config.writer import normalize_fingers
from src.core.types import AXIS_GESTURES
from src.gestures.base import BaseGesture
from src.gestures.pinch import (
    PinchGesture,
    PinchMotionArbiter,
    PinchSwipeGesture,
    PinchWheelGesture,
)
from src.gestures.pose import (
    PoseGesture,
    PoseSwipeGesture,
)


@dataclass(frozen=True, slots=True)
class GestureBuildOptions:
    """Per-binding tuning options forwarded when building a gesture recognizer."""

    threshold: Optional[float] = None
    axis: Optional[str] = None
    target_hand: Optional[str] = None


GestureFactory = Callable[[tuple[str, ...], GestureConfig, GestureBuildOptions], BaseGesture]


def _resolve_swipe_axis(gesture_name: str) -> Optional[str]:
    """Maps swipe event/axis names to 'horizontal', 'vertical', or None."""
    if gesture_name.endswith(("_horizontal", "_left", "_right")):
        return "horizontal"
    if gesture_name.endswith(("_vertical", "_up", "_down")):
        return "vertical"
    return None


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

    @property
    def specs(self) -> Mapping[str, GestureSpec]:
        """Read-only mapping of registered gesture specs keyed by spec name."""
        return MappingProxyType(self._specs)

    def spec_key_for_event(self, event_name: str) -> Optional[str]:
        """Returns the registered spec key associated with a discrete gesture event."""
        return self._event_to_key.get(event_name)

    def register(
        self,
        key: str,
        event_names: Sequence[str],
        default_fingers: Sequence[str],
        factory: GestureFactory,
    ) -> None:
        """Registers a gesture recognizer specification and its emitted event names."""
        norm_default = normalize_fingers(default_fingers) if default_fingers else ()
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
            factory=lambda fingers, cfg, opts: PinchWheelGesture(
                fingers=fingers,
                distance_threshold=cfg.pinch_wheel_distance_threshold,
                angle_threshold=(
                    opts.threshold if opts.threshold is not None else cfg.wheel_angle_threshold
                ),
                cooldown_sec=cfg.action_cooldown_sec,
                grace_frames=cfg.dropout_grace_frames,
                target_hand=opts.target_hand,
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
            factory=lambda fingers, cfg, opts: PinchSwipeGesture(
                fingers=fingers,
                distance_threshold=cfg.pinch_wheel_distance_threshold,
                step_threshold=(
                    opts.threshold if opts.threshold is not None else cfg.swipe_step_threshold
                ),
                cooldown_sec=cfg.action_cooldown_sec,
                grace_frames=cfg.dropout_grace_frames,
                axis=opts.axis,
                target_hand=opts.target_hand,
            ),
        )
        self.register(
            key="pinch",
            event_names=("pinch",),
            default_fingers=("thumb", "index"),
            factory=lambda fingers, cfg, _opts: PinchGesture(
                fingers=fingers,
                distance_threshold=cfg.pinch_distance_threshold,
                cooldown_sec=cfg.pinch_cooldown_sec,
                max_move_distance=min(0.03, cfg.swipe_step_threshold * 0.85),
                max_rotation_rad=min(0.22, cfg.wheel_angle_threshold * 0.8),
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
            factory=lambda fingers, cfg, opts: PoseSwipeGesture(
                fingers=fingers,
                step_threshold=(
                    opts.threshold if opts.threshold is not None else cfg.swipe_step_threshold
                ),
                cooldown_sec=cfg.action_cooldown_sec,
                pinch_exclusion_threshold=cfg.pinch_distance_threshold,
                grace_frames=cfg.dropout_grace_frames,
                axis=opts.axis,
                target_hand=opts.target_hand,
            ),
        )
        self.register(
            key="pose",
            event_names=("pose",),
            default_fingers=("index",),
            factory=lambda fingers, cfg, _opts: PoseGesture(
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
        """Deduplicates and instantiates isolated recognizers required by binding rules."""
        cfg = gesture_cfg or GestureConfig()
        required: list[tuple[str, tuple[str, ...], GestureBuildOptions]] = []
        seen: set[tuple[str, tuple[str, ...], GestureBuildOptions]] = set()

        for hand_label, rules in bindings.items():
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
                opts = (
                    GestureBuildOptions(
                        threshold=rule.threshold,
                        axis=_resolve_swipe_axis(rule.gesture),
                        target_hand=None if hand_label == "Any" else hand_label,
                    )
                    if spec_key.endswith(("_swipe", "_wheel"))
                    else GestureBuildOptions()
                )
                entry = (spec_key, fingers, opts)
                if entry not in seen:
                    seen.add(entry)
                    required.append(entry)

        recognizers = [
            self._specs[spec_key].factory(fingers, cfg, opts)
            for spec_key, fingers, opts in required
        ]
        _attach_pinch_motion_arbiters(recognizers)
        return recognizers


def _attach_pinch_motion_arbiters(recognizers: list[BaseGesture]) -> None:
    """Pairs coexisting PinchWheelGesture and PinchSwipeGesture recognizers sharing fingers on a hand."""
    wheels_by_fingers: dict[tuple[str, ...], list[PinchWheelGesture]] = {}
    swipes_by_fingers: dict[tuple[str, ...], list[PinchSwipeGesture]] = {}

    for rec in recognizers:
        if isinstance(rec, PinchWheelGesture):
            wheels_by_fingers.setdefault(rec.fingers, []).append(rec)
        elif isinstance(rec, PinchSwipeGesture):
            swipes_by_fingers.setdefault(rec.fingers, []).append(rec)

    for fingers, wheels in wheels_by_fingers.items():
        swipes = swipes_by_fingers.get(fingers)
        if not swipes:
            continue

        enabled_hands = frozenset(
            hand
            for hand in ("Right", "Left")
            if any(w.target_hand in (None, hand) for w in wheels)
            and any(s.target_hand in (None, hand) for s in swipes)
        )
        if not enabled_hands:
            continue

        wheel_entry = max(min(w.angle_threshold for w in wheels), 0.22)
        swipe_ref = min(s.step_threshold for s in swipes)
        axes = {s.axis for s in swipes}
        swipe_axis = next(iter(axes)) if len(axes) == 1 else None
        arbiter = PinchMotionArbiter(
            wheel_entry_threshold=wheel_entry,
            swipe_ref_threshold=swipe_ref,
            swipe_axis=swipe_axis,
            enabled_hands=enabled_hands,
        )
        for wheel in wheels:
            wheel.set_arbiter(arbiter)
        for swipe in swipes:
            swipe.set_arbiter(arbiter)
