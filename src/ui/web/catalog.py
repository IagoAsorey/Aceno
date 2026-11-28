"""Dynamic gesture/action catalog discovery and binding payload validation."""

from __future__ import annotations

from typing import Any

from src.actions.base import AxisAction, BaseAction
from src.actions.registry import create_actions
from src.config.schema import AppConfig, BindingRule
from src.config.writer import fingers_to_mask
from src.core.types import AXIS_GESTURES, FINGER_NAMES
from src.gestures.registry import GestureRegistry

_VALID_HANDS: tuple[str, ...] = ("Right", "Left", "Any")

_FINGER_ITEMS: list[dict[str, str]] = [
    {"id": "thumb", "label": "Pulgar"},
    {"id": "index", "label": "Índice"},
    {"id": "middle", "label": "Corazón"},
    {"id": "ring", "label": "Anular"},
    {"id": "pinky", "label": "Meñique"},
]

_GESTURE_LABELS: dict[str, str] = {
    "pinch_wheel": "Rueda con pellizco",
    "pose_wheel": "Rueda con pose",
    "pinch_swipe_horizontal": "Deslizar horizontal con pellizco",
    "pinch_swipe_vertical": "Deslizar vertical con pellizco",
    "pose_swipe_horizontal": "Deslizar horizontal con pose",
    "pose_swipe_vertical": "Deslizar vertical con pose",
    "pinch": "Pellizco",
    "pinch_wheel_right": "Pellizco rueda derecha",
    "pinch_wheel_left": "Pellizco rueda izquierda",
    "pinch_swipe_up": "Pellizco deslizar arriba",
    "pinch_swipe_down": "Pellizco deslizar abajo",
    "pinch_swipe_left": "Pellizco deslizar izquierda",
    "pinch_swipe_right": "Pellizco deslizar derecha",
    "pose": "Pose mantenida",
    "pose_wheel_right": "Pose rueda derecha",
    "pose_wheel_left": "Pose rueda izquierda",
    "pose_swipe_up": "Pose deslizar arriba",
    "pose_swipe_down": "Pose deslizar abajo",
    "pose_swipe_left": "Pose deslizar izquierda",
    "pose_swipe_right": "Pose deslizar derecha",
}


def _humanize_gesture(name: str) -> str:
    return _GESTURE_LABELS.get(name, name.replace("_", " ").capitalize())


def _gesture_family(name: str) -> str:
    return "pinch" if name.startswith("pinch") else "pose"


def _build_actions_catalog(app_config: AppConfig) -> list[dict[str, Any]]:
    """Introspects registered actions (axis, single, alias, and engine)."""
    raw_actions = create_actions(app_config.actions)
    axis_child_parent: dict[int, str] = {}

    for action_name, action in raw_actions.items():
        if isinstance(action, AxisAction):
            axis_child_parent[id(action.positive)] = action_name
            axis_child_parent[id(action.negative)] = action_name

    catalog_actions: list[dict[str, Any]] = []
    for action_name, action in raw_actions.items():
        if isinstance(action, AxisAction):
            catalog_actions.append(
                {
                    "name": action_name,
                    "label": f"{action.positive.label} / {action.negative.label}",
                    "kind": "axis",
                    "group": "axis",
                    "positive_label": action.positive.label,
                    "negative_label": action.negative.label,
                    "parent_axis": None,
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
                }
            )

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
                }
            )

    return catalog_actions


def _build_gestures_catalog() -> list[dict[str, Any]]:
    """Introspects axis and discrete gesture definitions from GestureRegistry and AXIS_GESTURES."""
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
            }
        )

    for spec in specs.values():
        default_mask = fingers_to_mask(spec.default_fingers)
        for event_name in spec.event_names:
            gestures.append(
                {
                    "name": event_name,
                    "label": _humanize_gesture(event_name),
                    "kind": "single",
                    "family": _gesture_family(event_name),
                    "default_fingers": list(default_mask),
                }
            )

    return gestures


def build_catalog(app_config: AppConfig) -> dict[str, Any]:
    """Builds the dynamic action, gesture, hand, and finger metadata catalog."""
    return {
        "actions": _build_actions_catalog(app_config),
        "gestures": _build_gestures_catalog(),
        "hands": [
            {"id": "Right", "label": "Derecha (Right)"},
            {"id": "Left", "label": "Izquierda (Left)"},
            {"id": "Any", "label": "Cualquiera (Any)"},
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
                }
            )
    return serialized


def validate_and_parse_bindings_payload(
    raw_rules: Any,
    catalog: dict[str, Any],
) -> tuple[dict[str, list[BindingRule]], list[str]]:
    """Validates raw binding rules from the Web UI and converts them to BindingRule mappings."""
    if not isinstance(raw_rules, list):
        return {}, ["El campo 'bindings' debe ser una lista de reglas."]

    actions_by_name = {a["name"]: a for a in catalog["actions"]}
    gestures_by_name = {g["name"]: g for g in catalog["gestures"]}

    errors: list[str] = []
    grouped: dict[str, list[BindingRule]] = {}
    seen_keys: dict[tuple[str, str, tuple[str, ...]], int] = {}

    for idx, item in enumerate(raw_rules):
        prefix = f"Enlace #{idx + 1}"
        if not isinstance(item, dict):
            errors.append(f"{prefix}: formato inválido.")
            continue

        hand = item.get("hand")
        gesture = item.get("gesture")
        action = item.get("action")
        raw_fingers = item.get("fingers")

        if hand not in _VALID_HANDS:
            errors.append(
                f"{prefix}: mano '{hand}' no válida (usa Right, Left o Any)."
            )
            continue

        gesture_meta = gestures_by_name.get(gesture) if isinstance(gesture, str) else None
        if gesture_meta is None:
            errors.append(f"{prefix}: gesto desconocido '{gesture}'.")
            continue

        action_meta = actions_by_name.get(action) if isinstance(action, str) else None
        if action_meta is None:
            errors.append(f"{prefix}: acción desconocida '{action}'.")
            continue

        if gesture_meta["kind"] != action_meta["kind"]:
            expected_kind = "eje" if action_meta["kind"] == "axis" else "puntual"
            errors.append(
                f"{prefix}: '{action}' es una acción {expected_kind} y no es compatible con '{gesture}'."
            )
            continue

        if (
            not isinstance(raw_fingers, list)
            or len(raw_fingers) != 5
            or not all(isinstance(v, (int, bool)) and int(v) in (0, 1) for v in raw_fingers)
        ):
            errors.append(
                f"{prefix}: 'fingers' debe ser una lista de 5 valores 0/1."
            )
            continue

        mask = [int(bool(v)) for v in raw_fingers]
        active_count = sum(mask)
        if active_count == 0:
            errors.append(f"{prefix}: selecciona al menos un dedo.")
            continue

        if gesture_meta["family"] == "pinch":
            if mask[0] != 1 or active_count < 2:
                errors.append(
                    f"{prefix}: los gestos de tipo pellizco ('{gesture}') requieren el pulgar y al menos otro dedo."
                )
                continue

        fingers_tuple = tuple(
            name for name, bit in zip(FINGER_NAMES, mask) if bit
        )
        dedup_key = (hand, gesture, fingers_tuple)
        if dedup_key in seen_keys:
            other_idx = seen_keys[dedup_key]
            errors.append(
                f"{prefix}: regla duplicada con el Enlace #{other_idx + 1} ({hand} + {gesture} + {mask})."
            )
            continue
        seen_keys[dedup_key] = idx

        invert = bool(item.get("invert", False)) if gesture_meta["kind"] == "axis" else False
        grouped.setdefault(hand, []).append(
            BindingRule(
                gesture=gesture,
                action=action,
                fingers=fingers_tuple,
                invert=invert,
            )
        )

    return grouped, errors
