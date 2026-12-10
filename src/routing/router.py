"""Pure gesture-to-action router with support for directional axis bindings."""

from __future__ import annotations

from typing import Optional

from src.config.schema import BindingRule
from src.core.types import AXIS_GESTURES, GestureEvent


class GestureRouter:
    """Resolves GestureEvent instances into configured binding rules and optional directions."""

    def __init__(self, bindings: Optional[dict[str, list[BindingRule]]] = None) -> None:
        self.bindings: dict[str, list[BindingRule]] = {}
        self.set_bindings(bindings)

    def set_bindings(self, bindings: Optional[dict[str, list[BindingRule]]]) -> None:
        """Replaces the active binding map with a defensive copy."""
        self.bindings = {
            hand: list(rules) for hand, rules in (bindings or {}).items()
        }

    def resolve_rule(
        self, event: GestureEvent
    ) -> Optional[tuple[BindingRule, Optional[bool]]]:
        """Looks up `(BindingRule, direction)` matching `(hand_label, gesture_name, fingers)`.

        `direction` is `True` for positive axis events, `False` for negative axis events
        (flipped when `rule.invert` is True), or `None` for exact single-event bindings.
        """
        target_hands = (
            (event.hand_label, "Any") if event.hand_label != "Any" else ("Any",)
        )
        for target_hand in target_hands:
            for rule in self.bindings.get(target_hand, []):
                if rule.fingers is not None and rule.fingers != event.fingers:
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
