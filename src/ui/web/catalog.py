"""Dynamic gesture/action catalog discovery and binding payload validation."""

from __future__ import annotations

import math
from typing import Any, Optional

from src.actions.base import AxisAction, BaseAction
from src.actions.registry import create_actions
from src.config.schema import AppConfig, BindingRule, GestureConfig
from src.config.writer import HAND_ORDER, fingers_to_mask, ordered_hands
from src.core.types import AXIS_GESTURES, FINGER_NAMES
from src.gestures.registry import GestureRegistry

# Ordered to match the 5-element binary finger bitmask [thumb..pinky].
_FINGER_ITEMS: list[dict[str, str]] = [
    {"id": name, "label": name.capitalize()} for name in FINGER_NAMES
]

_GESTURE_LABELS: dict[str, str] = {
    "pinch": "Pinch",
    "pinch_swipe_right": "Pinch Swipe Right",
    "pinch_swipe_left": "Pinch Swipe Left",
    "pinch_swipe_up": "Pinch Swipe Up",
    "pinch_swipe_down": "Pinch Swipe Down",
    "pinch_swipe_horizontal": "Pinch Swipe (Horizontal)",
    "pinch_swipe_vertical": "Pinch Swipe (Vertical)",
    "pinch_wheel_right": "Pinch Wheel Right",
    "pinch_wheel_left": "Pinch Wheel Left",
    "pinch_wheel": "Pinch Wheel",
    "pose": "Pose Hold",
    "pose_swipe_right": "Pose Swipe Right",
    "pose_swipe_left": "Pose Swipe Left",
    "pose_swipe_up": "Pose Swipe Up",
    "pose_swipe_down": "Pose Swipe Down",
    "pose_swipe_horizontal": "Pose Swipe (Horizontal)",
    "pose_swipe_vertical": "Pose Swipe (Vertical)",
}

_GESTURE_DIRECTION_ORDER: dict[str, int] = {
    "horizontal": 0,
    "vertical": 1,
    "right": 2,
    "left": 3,
    "up": 4,
    "down": 5,
}

# Maps backend module leaf / custom group to (display title, sort rank).
_ACTION_CATEGORY_META: dict[str, tuple[str, int]] = {
    "audio": ("Audio & Media", 0),
    "brightness": ("Display", 1),
    "microphone": ("Microphone", 2),
    "windows": ("Windows & Workspaces", 3),
    "custom": ("Custom", 4),
    "other": ("Other", 5),
}

_ACTION_LABELS: dict[str, str] = {
    "volume": "Volume (Up / Down)",
    "volume_up": "Volume Up",
    "volume_down": "Volume Down",
    "volume_mute": "Mute Volume",
    "play_pause": "Play / Pause",
    "media_track": "Media Track (Next / Prev)",
    "next_track": "Next Track",
    "previous_track": "Previous Track",
    "brightness": "Brightness (Up / Down)",
    "brightness_up": "Brightness Up",
    "brightness_down": "Brightness Down",
    "nightlight_toggle": "Toggle Nightlight",
    "mic_mute": "Mute Microphone",
    "workspace": "Workspace (Next / Prev)",
    "workspace_next": "Next Workspace",
    "workspace_prev": "Previous Workspace",
    "window_switch": "Switch Window (Next / Prev)",
    "window_next": "Next Window",
    "window_prev": "Previous Window",
    "browser_tab": "Browser Tab (Next / Prev)",
    "tab_next": "Next Tab",
    "tab_prev": "Previous Tab",
    "window_float": "Floating Window",
}


_GESTURE_FAMILY_LABELS: dict[str, str] = {
    "pinch": "Pinch",
    "pose": "Pose",
}


def _humanize_gesture(name: str) -> str:
    """Returns a readable display label for a gesture identifier."""
    return _GESTURE_LABELS.get(name, name.replace("_", " ").title())


def _gesture_family(name: str) -> str:
    """Classifies a gesture name into either 'pinch' or 'pose'."""
    return "pinch" if name.startswith("pinch") else "pose"


def _gesture_sort_key(name: str, kind: str) -> tuple[int, int, int, str]:
    """Orders gestures as Pinch -> Pinch Swipe -> Pinch Wheel -> Pose -> Pose Swipe."""
    kind_rank = 0 if kind == "single" else 1
    if name == "pinch":
        subfamily_rank = 0
    elif name.startswith("pinch_swipe"):
        subfamily_rank = 1
    elif name.startswith("pinch_wheel"):
        subfamily_rank = 2
    elif name == "pose":
        subfamily_rank = 3
    elif name.startswith("pose_swipe"):
        subfamily_rank = 4
    else:
        subfamily_rank = 5

    suffix = name.rsplit("_", 1)[-1]
    dir_rank = _GESTURE_DIRECTION_ORDER.get(suffix, 6)
    return (kind_rank, subfamily_rank, dir_rank, name)


def _humanize_action(action_name: str, fallback_label: str) -> str:
    """Returns a clean single display label for an action."""
    if action_name in _ACTION_LABELS:
        return _ACTION_LABELS[action_name]
    if fallback_label == action_name.upper():
        return action_name.replace("_", " ").title()
    return fallback_label


def _action_category(
    action_name: str,
    action: BaseAction | AxisAction,
    parent_axis_action: Optional[AxisAction],
    custom_names: set[str],
) -> str:
    """Determines an action's category from its defining module or custom config."""
    if action_name in custom_names:
        return "custom"
    # AxisCommandAction child actions are generic BaseActions defined in src.actions.base;
    # inspect the parent AxisAction so aliases group alongside their parent module.
    source_obj = parent_axis_action if parent_axis_action is not None else action
    module_parts = type(source_obj).__module__.split(".")
    # Ignore flat backend entry modules (e.g. src.actions.backends.windows) so an OS name
    # never collides with a functional action category like windows/workspaces.
    if len(module_parts) >= 2 and module_parts[-2] == "backends":
        return "other"
    module_leaf = module_parts[-1]
    return module_leaf if module_leaf in _ACTION_CATEGORY_META else "other"


def _build_actions_catalog(app_config: AppConfig) -> list[dict[str, Any]]:
    """Introspects registered actions grouped by category, with axis actions below their singles."""
    raw_actions = create_actions(app_config.actions)
    custom_names = set(app_config.actions.custom.keys())

    # Track AxisAction registration order and child BaseActions so each axis action
    # sorts directly beneath its positive/negative single aliases inside its category.
    orig_order: dict[str, int] = {}
    axis_child_parent: dict[int, tuple[str, AxisAction]] = {}
    action_name_by_obj_id: dict[int, str] = {}
    for idx, (action_name, action) in enumerate(raw_actions.items()):
        orig_order[action_name] = idx
        if isinstance(action, AxisAction):
            axis_child_parent[id(action.positive)] = (action_name, action)
            axis_child_parent[id(action.negative)] = (action_name, action)
        elif isinstance(action, BaseAction):
            action_name_by_obj_id[id(action)] = action_name

    catalog_actions: list[dict[str, Any]] = []
    for action_name, action in raw_actions.items():
        if isinstance(action, AxisAction):
            category = _action_category(action_name, action, None, custom_names)
            category_label = _ACTION_CATEGORY_META[category][0]
            pos_name = action_name_by_obj_id.get(id(action.positive), "")
            neg_name = action_name_by_obj_id.get(id(action.negative), "")
            pos_label = (
                _humanize_action(pos_name, action.positive.label)
                if pos_name
                else action.positive.label
            )
            neg_label = (
                _humanize_action(neg_name, action.negative.label)
                if neg_name
                else action.negative.label
            )
            step_spec = action.step_spec
            catalog_actions.append(
                {
                    "name": action_name,
                    "label": _humanize_action(action_name, f"{pos_label} / {neg_label}"),
                    "kind": "axis",
                    "category": category,
                    "category_label": category_label,
                    "positive_label": pos_label,
                    "negative_label": neg_label,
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
            parent_info = axis_child_parent.get(id(action))
            parent_axis = parent_info[0] if parent_info else None
            parent_axis_obj = parent_info[1] if parent_info else None
            category = _action_category(action_name, action, parent_axis_obj, custom_names)
            category_label = _ACTION_CATEGORY_META[category][0]
            catalog_actions.append(
                {
                    "name": action_name,
                    "label": _humanize_action(action_name, action.label),
                    "kind": "single",
                    "category": category,
                    "category_label": category_label,
                    "parent_axis": parent_axis,
                    "step": None,
                }
            )

    def _action_sort_key(item: dict[str, Any]) -> tuple[int, int, int, int, int]:
        cat_rank = _ACTION_CATEGORY_META[item["category"]][1]
        idx = orig_order[item["name"]]
        if item["kind"] == "axis":
            return (cat_rank, 1, idx, 1, idx)
        parent_name = item["parent_axis"]
        if parent_name is not None:
            return (cat_rank, 1, orig_order[parent_name], 0, idx)
        return (cat_rank, 0, idx, 0, idx)

    catalog_actions.sort(key=_action_sort_key)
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
    specs = registry.specs

    gestures: list[dict[str, Any]] = []
    for axis_name, (pos_event, neg_event) in AXIS_GESTURES.items():
        spec_key = registry.spec_key_for_event(pos_event)
        spec = specs.get(spec_key) if spec_key else None
        default_mask = (
            fingers_to_mask(spec.default_fingers) if spec else [0, 1, 0, 0, 0]
        )
        family = _gesture_family(axis_name)
        gestures.append(
            {
                "name": axis_name,
                "label": _humanize_gesture(axis_name),
                "kind": "axis",
                "family": family,
                "family_label": _GESTURE_FAMILY_LABELS.get(family, family.capitalize()),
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
            family = _gesture_family(event_name)
            gestures.append(
                {
                    "name": event_name,
                    "label": _humanize_gesture(event_name),
                    "kind": "single",
                    "family": family,
                    "family_label": _GESTURE_FAMILY_LABELS.get(family, family.capitalize()),
                    "default_fingers": list(default_mask),
                    "movement": movement,
                }
            )

    gestures.sort(key=lambda g: _gesture_sort_key(g["name"], g["kind"]))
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

    serialized: list[dict[str, Any]] = []
    for hand in ordered_hands(bindings):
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

        if hand not in HAND_ORDER:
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
            if not math.isfinite(val) or val < (min_t - 1e-6) or val > (max_t + 1e-6):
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
