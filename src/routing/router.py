"""Pure gesture-to-action router."""

from __future__ import annotations

from typing import Any, Optional

from src.settings.schema import BindingRule
from src.core.types import GestureEvent
from src.gestures.poses import normalize_fingers


class GestureRouter:
    """Resolves GestureEvent instances into configured action names."""

    def __init__(self, bindings: Optional[dict[str, list[BindingRule]]] = None) -> None:
        self.bindings: dict[str, list[BindingRule]] = {
            hand: list(rules) for hand, rules in (bindings or {}).items()
        }

    def resolve(self, event: GestureEvent) -> Optional[str]:
        """Looks up the action name matching (hand_label, gesture_name, fingers)."""
        for target_hand in (event.hand_label, "Any"):
            for rule in self.bindings.get(target_hand, []):
                if rule.gesture != event.name:
                    continue
                if (
                    rule.fingers is None
                    or event.fingers is None
                    or rule.fingers == event.fingers
                ):
                    return rule.action
        return None

    def bind(
        self,
        hand_label: str,
        gesture_name: str,
        action_name: str,
        fingers: Optional[Any] = None,
    ) -> BindingRule:
        """Assigns or updates the action triggered by a gesture (and optional finger set) on a hand."""
        norm_fingers = normalize_fingers(fingers) if fingers is not None else None
        hand_rules = self.bindings.setdefault(hand_label, [])
        new_rule = BindingRule(
            gesture=gesture_name,
            action=action_name,
            fingers=norm_fingers,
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
                )
                hand_rules[idx] = updated_rule
                return updated_rule

        hand_rules.append(new_rule)
        return new_rule
