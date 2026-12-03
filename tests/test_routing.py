"""Tests for src.routing (GestureRouter priority, axis inversion, and binding matching)."""

from __future__ import annotations

from pathlib import Path

from src.config.loader import load_config
from src.config.schema import DEFAULT_CONFIG_PATH, BindingRule
from src.core.types import GestureEvent
from src.routing.router import GestureRouter


def test_router_priority_axis_inversion_and_finger_matching() -> None:
    assert not hasattr(GestureRouter, "resolve_with_direction")
    assert not hasattr(GestureRouter, "resolve")
    assert not hasattr(GestureRouter, "bind")

    right_rule = BindingRule(
        gesture="pinch_wheel", action="volume", fingers=("thumb", "index"), invert=False
    )
    any_rule = BindingRule(
        gesture="pinch_wheel", action="brightness", fingers=("thumb", "index"), invert=True
    )
    strict_rule = BindingRule(
        gesture="pose", action="mic_mute", fingers=("index",)
    )
    wildcard_rule = BindingRule(gesture="pose", action="play_pause", fingers=None)

    source = {"Right": [right_rule], "Any": [any_rule, strict_rule, wildcard_rule]}
    router = GestureRouter(source)

    # Mutating source must not affect internal bindings
    source["Right"].clear()
    assert len(router.bindings["Right"]) == 1

    # Hand-specific beats Any
    assert router.resolve_rule(
        GestureEvent(hand_label="Right", name="pinch_wheel_right", fingers=("thumb", "index"))
    ) == (right_rule, True)

    # Fallback to Any + invert=True flips direction
    assert router.resolve_rule(
        GestureEvent(hand_label="Left", name="pinch_wheel_right", fingers=("thumb", "index"))
    ) == (any_rule, False)
    assert router.resolve_rule(
        GestureEvent(hand_label="Left", name="pinch_wheel_left", fingers=("thumb", "index"))
    ) == (any_rule, True)
    assert router.resolve_rule(
        GestureEvent(hand_label="Any", name="pinch_wheel_left", fingers=("thumb", "index"))
    ) == (any_rule, True)

    # Strict rule rejects event.fingers=None while wildcard matches it
    assert router.resolve_rule(
        GestureEvent(hand_label="Left", name="pose", fingers=None)
    ) == (wildcard_rule, None)
    assert router.resolve_rule(
        GestureEvent(hand_label="Left", name="pose", fingers=("index",))
    ) == (strict_rule, None)


def test_router_set_bindings_and_default_config() -> None:
    rule = BindingRule(gesture="pinch", action="volume_mute", fingers=("thumb", "index"))
    router = GestureRouter({})
    new_map = {"Left": [rule]}
    router.set_bindings(new_map)
    new_map["Left"].clear()

    assert router.resolve_rule(
        GestureEvent(hand_label="Left", name="pinch", fingers=("thumb", "index"))
    ) == (rule, None)

    cfg = load_config(DEFAULT_CONFIG_PATH)
    cfg_router = GestureRouter(cfg.bindings)
    resolved = cfg_router.resolve_rule(
        GestureEvent(hand_label="Right", name="pinch_wheel_left", fingers=("thumb", "index", "middle"))
    )
    assert resolved is not None
    assert resolved[0].action == "volume" and resolved[1] is False
