"""Dynamic gesture/action catalog discovery and binding payload validation."""

from __future__ import annotations

from typing import Any, Optional

from src.actions.base import AxisAction, BaseAction
from src.actions.registry import create_actions
from src.config.schema import AppConfig, BindingRule, GestureConfig
from src.config.writer import fingers_to_mask
from src.core.types import AXIS_GESTURES, FINGER_NAMES
from src.gestures.registry import GestureRegistry

_VALID_HANDS: tuple[str, ...] = ("Right", "Left", "Any")

# Ordered to match the 5-element binary finger bitmask [thumb..pinky].
_FINGER_ITEMS: list[dict[str, str]] = [
    {"id": "thumb", "label": "Thumb"},
    {"id": "index", "label": "Index"},
    {"id": "middle", "label": "Middle"},
    {"id": "ring", "label": "Ring"},
    {"id": "pinky", "label": "Pinky"},
]

_GESTURE_LABELS: dict[str, str] = {
    "pinch": "Pinch",
    "pinch_wheel": "Pinch wheel",
    "pinch_wheel_right": "Pinch wheel right",
    "pinch_wheel_left": "Pinch wheel left",
    "pinch_swipe_horizontal": "Pinch swipe horizontal",
    "pinch_swipe_vertical": "Pinch swipe vertical",
    "pinch_swipe_up": "Pinch swipe up",
    "pinch_swipe_down": "Pinch swipe down",
    "pinch_swipe_left": "Pinch swipe left",
    "pinch_swipe_right": "Pinch swipe right",

    "pose": "Pose hold",
    "pose_wheel": "Pose wheel",
    "pose_wheel_right": "Pose wheel right",
    "pose_wheel_left": "Pose wheel left",
    "pose_swipe_horizontal": "Pose swipe horizontal",
    "pose_swipe_vertical": "Pose swipe vertical",
    "pose_swipe_up": "Pose swipe up",
    "pose_swipe_down": "Pose swipe down",
    "pose_swipe_left": "Pose swipe left",
    "pose_swipe_right": "Pose swipe right",
}


def _humanize_gesture(name: str) -> str:
    """Returns a readable display label for a gesture identifier."""
    return _GESTURE_LABELS.get(name, name.replace("_", " ").capitalize())


def _gesture_family(name: str) -> str:
    """Classifies a gesture name into either 'pinch' or 'pose'."""
    return "pinch" if name.startswith("pinch") else "pose"


def _build_actions_catalog(app_config: AppConfig) -> list[dict[str, Any]]:
    """Introspects registered actions into axis, single, alias, and engine entries."""
    raw_actions = create_actions(app_config.actions)

    # Track BaseActions that belong to a parent AxisAction so the UI can
    # group individual aliases (e.g. volume_up) separately from standalone actions.
    axis_child_parent: dict[int, str] = {}
    for action_name, action in raw_actions.items():
        if isinstance(action, AxisAction):
            axis_child_parent[id(action.positive)] = action_name
            axis_child_parent[id(action.negative)] = action_name

    catalog_actions: list[dict[str, Any]] = []
    for action_name, action in raw_actions.items():
        if isinstance(action, AxisAction):
            step_spec = action.step_spec
            catalog_actions.append(
                {
                    "name": action_name,
                    "label": f"{action.positive.label} / {action.negative.label}",
                    "kind": "axis",
                    "group": "axis",
                    "positive_label": action.positive.label,
                    "negative_label": action.negative.label,
                    "parent_axis": None,
                    "step": (
                        {
                            "default": step_spec.default,
                            "min": step_spec.min_value,
                            "max": step_spec.max_value,
                            "unit": step_spec.unit,
                        }
                        if step_spec is not None
                        else None
                    ),
                }
            )
        elif isinstance(action, BaseAction):
            parent_axis = axis_child_parent.get(id(action))
            catalog_actions.append(
                {
                    "name": action_name,
                    "label": action.label,
                    "kind": "single",
                    "group": "axis_alias" if parent_axis else "single",
                    "parent_axis": parent_axis,
                    "step": None,
                }
            )

    # Include built-in engine control actions wired by GestureEngine at runtime.
    engine_defaults = [
        ("toggle_pause", "PAUSED / RESUMED"),
        ("next_profile", "NEXT PROFILE"),
    ]
    existing_names = {entry["name"] for entry in catalog_actions}
    for name, label in engine_defaults:
        if name not in existing_names:
            catalog_actions.append(
                {
                    "name": name,
                    "label": label,
                    "kind": "single",
                    "group": "engine",
                    "parent_axis": None,
                    "step": None,
                }
            )

    return catalog_actions


def _movement_meta_for_spec(
    spec_key: Optional[str], gesture_cfg: GestureConfig
) -> Optional[dict[str, Any]]:
    """Returns displacement/angle slider metadata for swipe or wheel gesture families."""
    if not spec_key:
        return None
    if spec_key.endswith("_swipe"):
        return {
            "kind": "swipe",
            "default_threshold": gesture_cfg.swipe_step_threshold,
            "min_threshold": 0.015,
            "max_threshold": 0.20,
            "step_threshold": 0.005,
            "unit": "",
        }
    if spec_key.endswith("_wheel"):
        return {
            "kind": "wheel",
            "default_threshold": gesture_cfg.wheel_angle_threshold,
            "min_threshold": 0.08,
            "max_threshold": 0.80,
            "step_threshold": 0.02,
            "unit": "rad",
        }
    return None


def _build_gestures_catalog(gesture_cfg: GestureConfig) -> list[dict[str, Any]]:
    """Introspects axis and discrete gesture definitions from GestureRegistry."""
    registry = GestureRegistry()
    specs = registry._specs
    event_to_spec = registry._event_to_key

    gestures: list[dict[str, Any]] = []
    for axis_name, (pos_event, neg_event) in AXIS_GESTURES.items():
        spec_key = event_to_spec.get(pos_event)
        spec = specs.get(spec_key) if spec_key else None
        default_mask = (
            fingers_to_mask(spec.default_fingers) if spec else [0, 1, 0, 0, 0]
        )
        gestures.append(
            {
                "name": axis_name,
                "label": _humanize_gesture(axis_name),
                "kind": "axis",
                "family": _gesture_family(axis_name),
                "default_fingers": default_mask,
                "positive_event": pos_event,
                "negative_event": neg_event,
                "movement": _movement_meta_for_spec(spec_key, gesture_cfg),
            }
        )

    for spec in specs.values():
        default_mask = fingers_to_mask(spec.default_fingers)
        movement = _movement_meta_for_spec(spec.key, gesture_cfg)
        for event_name in spec.event_names:
            gestures.append(
                {
                    "name": event_name,
                    "label": _humanize_gesture(event_name),
                    "kind": "single",
                    "family": _gesture_family(event_name),
                    "default_fingers": list(default_mask),
                    "movement": movement,
                }
            )

    return gestures


def build_catalog(app_config: AppConfig) -> dict[str, Any]:
    """Builds the dynamic action, gesture, hand, and finger metadata catalog."""
    return {
        "actions": _build_actions_catalog(app_config),
        "gestures": _build_gestures_catalog(app_config.gestures),
        "hands": [
            {"id": "Right", "label": "Right"},
            {"id": "Left", "label": "Left"},
            {"id": "Any", "label": "Any"},
        ],
        "fingers": list(_FINGER_ITEMS),
    }


def serialize_bindings(
    bindings: dict[str, list[BindingRule]],
    catalog: dict[str, Any],
) -> list[dict[str, Any]]:
    """Flattens per-hand BindingRule mappings into ordered JSON-serializable entries."""
    gestures_by_name = {g["name"]: g for g in catalog["gestures"]}
    priority = [hand for hand in _VALID_HANDS if bindings.get(hand)]
    others = sorted(
        hand for hand, rules in bindings.items() if hand not in _VALID_HANDS and rules
    )

    serialized: list[dict[str, Any]] = []
    for hand in [*priority, *others]:
        for rule in bindings[hand]:
            if rule.fingers is not None:
                mask = fingers_to_mask(rule.fingers)
            else:
                gesture_meta = gestures_by_name.get(rule.gesture)
                mask = (
                    list(gesture_meta["default_fingers"])
                    if gesture_meta
                    else [0, 1, 0, 0, 0]
                )
            serialized.append(
                {
                    "hand": hand,
                    "gesture": rule.gesture,
                    "fingers": mask,
                    "action": rule.action,
                    "invert": bool(rule.invert),
                    "threshold": rule.threshold,
                    "step": rule.step,
                }
            )
    return serialized


def validate_and_parse_bindings_payload(
    raw_rules: Any,
    catalog: dict[str, Any],
) -> tuple[dict[str, list[BindingRule]], list[str]]:
    """Validates raw binding rules from the Web UI and converts them to BindingRule mappings."""
    if not isinstance(raw_rules, list):
        return {}, ["The 'bindings' field must be a list of rules."]

    actions_by_name = {a["name"]: a for a in catalog["actions"]}
    gestures_by_name = {g["name"]: g for g in catalog["gestures"]}

    errors: list[str] = []
    grouped: dict[str, list[BindingRule]] = {}
    seen_keys: dict[tuple[str, str, tuple[str, ...]], int] = {}

    for idx, item in enumerate(raw_rules):
        prefix = f"Binding #{idx + 1}"
        if not isinstance(item, dict):
            errors.append(f"{prefix}: invalid entry format.")
            continue

        hand = item.get("hand")
        gesture = item.get("gesture")
        action = item.get("action")
        raw_fingers = item.get("fingers")

        if hand not in _VALID_HANDS:
            errors.append(
                f"{prefix}: invalid hand '{hand}' (expected Right, Left, or Any)."
            )
            continue

        gesture_meta = gestures_by_name.get(gesture) if isinstance(gesture, str) else None
        if gesture_meta is None:
            errors.append(f"{prefix}: unknown gesture '{gesture}'.")
            continue

        action_meta = actions_by_name.get(action) if isinstance(action, str) else None
        if action_meta is None:
            errors.append(f"{prefix}: unknown action '{action}'.")
            continue

        if gesture_meta["kind"] != action_meta["kind"]:
            errors.append(
                f"{prefix}: '{action}' is a {action_meta['kind']} action and is incompatible with '{gesture}'."
            )
            continue

        if (
            not isinstance(raw_fingers, list)
            or len(raw_fingers) != 5
            or not all(isinstance(v, (int, bool)) and int(v) in (0, 1) for v in raw_fingers)
        ):
            errors.append(
                f"{prefix}: 'fingers' must be a 5-element list of 0/1 values."
            )
            continue

        mask = [int(bool(v)) for v in raw_fingers]
        active_count = sum(mask)
        if active_count == 0:
            errors.append(f"{prefix}: select at least one finger.")
            continue

        # Pinch detectors measure distance from Thumb to the selected finger(s).
        if gesture_meta["family"] == "pinch":
            if mask[0] != 1 or active_count < 2:
                errors.append(
                    f"{prefix}: pinch gestures ('{gesture}') require Thumb and at least one other finger."
                )
                continue

        fingers_tuple = tuple(
            name for name, bit in zip(FINGER_NAMES, mask) if bit
        )
        dedup_key = (hand, gesture, fingers_tuple)
        if dedup_key in seen_keys:
            other_idx = seen_keys[dedup_key]
            errors.append(
                f"{prefix}: duplicate binding with Binding #{other_idx + 1} ({hand} + {gesture} + {mask})."
            )
            continue
        seen_keys[dedup_key] = idx

        # Direction inversion and movement tuning apply to movement-based gestures.
        movement_meta = gesture_meta.get("movement")
        raw_threshold = item.get("threshold")
        threshold: Optional[float] = None
        if raw_threshold is not None and movement_meta is not None:
            if isinstance(raw_threshold, bool) or not isinstance(raw_threshold, (int, float)):
                errors.append(f"{prefix}: 'threshold' must be a number.")
                continue
            val = float(raw_threshold)
            min_t = float(movement_meta["min_threshold"])
            max_t = float(movement_meta["max_threshold"])
            if val < (min_t - 1e-6) or val > (max_t + 1e-6):
                errors.append(
                    f"{prefix}: 'threshold' ({val}) must be between {min_t} and {max_t}."
                )
                continue
            default_t = float(movement_meta["default_threshold"])
            threshold = None if abs(val - default_t) <= 1e-6 else round(val, 4)

        step_meta = action_meta.get("step")
        raw_step = item.get("step")
        step: Optional[int] = None
        if raw_step is not None and step_meta is not None:
            if isinstance(raw_step, bool) or not isinstance(raw_step, int):
                errors.append(f"{prefix}: 'step' must be an integer.")
                continue
            if raw_step < int(step_meta["min"]) or raw_step > int(step_meta["max"]):
                errors.append(
                    f"{prefix}: 'step' ({raw_step}) must be between {step_meta['min']} and {step_meta['max']}."
                )
                continue
            step = None if raw_step == int(step_meta["default"]) else int(raw_step)

        invert = bool(item.get("invert", False)) if gesture_meta["kind"] == "axis" else False
        grouped.setdefault(hand, []).append(
            BindingRule(
                gesture=gesture,
                action=action,
                fingers=fingers_tuple,
                invert=invert,
                threshold=threshold,
                step=step,
            )
        )

    return grouped, errors
