"""Pure gesture-to-action router with support for directional axis bindings."""

from __future__ import annotations

from typing import Any, Optional

from src.config.schema import BindingRule
from src.config.writer import normalize_fingers
from src.core.types import AXIS_GESTURES, GestureEvent


class GestureRouter:
    """Resolves GestureEvent instances into configured action names and optional directions."""

    def __init__(self, bindings: Optional[dict[str, list[BindingRule]]] = None) -> None:
        self.bindings: dict[str, list[BindingRule]] = {
            hand: list(rules) for hand, rules in (bindings or {}).items()
        }

    def resolve_rule(
        self, event: GestureEvent
    ) -> Optional[tuple[BindingRule, Optional[bool]]]:
        """Looks up `(BindingRule, direction)` matching `(hand_label, gesture_name, fingers)`.

        `direction` is `True` for positive axis events, `False` for negative axis events
        (flipped when `rule.invert` is True), or `None` for exact single-event bindings.
        """
        for target_hand in (event.hand_label, "Any"):
            for rule in self.bindings.get(target_hand, []):
                if (
                    rule.fingers is not None
                    and event.fingers is not None
                    and rule.fingers != event.fingers
                ):
                    continue

                if rule.gesture == event.name:
                    return rule, None

                if axis_pair := AXIS_GESTURES.get(rule.gesture):
                    pos_event, neg_event = axis_pair
                    if event.name == pos_event:
                        return rule, not rule.invert
                    if event.name == neg_event:
                        return rule, rule.invert
        return None

    def resolve_with_direction(
        self, event: GestureEvent
    ) -> Optional[tuple[str, Optional[bool]]]:
        """Looks up `(action_name, direction)` matching `(hand_label, gesture_name, fingers)`."""
        resolved = self.resolve_rule(event)
        if resolved is None:
            return None
        rule, direction = resolved
        return rule.action, direction

    def resolve(self, event: GestureEvent) -> Optional[str]:
        """Looks up the action name matching (hand_label, gesture_name, fingers)."""
        resolved = self.resolve_with_direction(event)
        return resolved[0] if resolved is not None else None

    def bind(
        self,
        hand_label: str,
        gesture_name: str,
        action_name: str,
        fingers: Optional[Any] = None,
        invert: bool = False,
    ) -> BindingRule:
        """Assigns or updates the action triggered by a gesture (and optional finger set) on a hand."""
        norm_fingers = normalize_fingers(fingers) if fingers is not None else None
        hand_rules = self.bindings.setdefault(hand_label, [])
        new_rule = BindingRule(
            gesture=gesture_name,
            action=action_name,
            fingers=norm_fingers,
            invert=invert,
        )

        for idx, rule in enumerate(hand_rules):
            if rule.gesture == gesture_name and (
                norm_fingers is None or rule.fingers == norm_fingers
            ):
                updated_fingers = norm_fingers if norm_fingers is not None else rule.fingers
                updated_rule = BindingRule(
                    gesture=gesture_name,
                    action=action_name,
                    fingers=updated_fingers,
                    invert=invert,
                )
                hand_rules[idx] = updated_rule
                return updated_rule

        hand_rules.append(new_rule)
        return new_rule
