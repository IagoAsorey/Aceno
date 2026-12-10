"""Tests for src.gestures (poses, movement trackers, pinch/pose recognizers, registry)."""

from __future__ import annotations

import math

import pytest

from src.config.defaults import build_default_config
from src.config.schema import BindingRule, GestureConfig
from src.core.types import AXIS_GESTURES, HandData, Landmark
from src.gestures import movements, pinch, pose, poses
from src.gestures.registry import GestureRegistry
from tests.conftest import FakeClock, make_hand


def test_poses_geometry_and_canonical_fast_path() -> None:
    canonical = ("thumb", "index")
    assert poses._ensure_finger_tuple(canonical) is canonical
    assert poses._ensure_finger_tuple(("index", "thumb")) == ("thumb", "index")
    assert poses._ensure_finger_tuple([1, 1, 0, 0, 0]) == ("thumb", "index")

    assert not hasattr(poses, "pinch_distance")
    assert not hasattr(poses, "is_pinch")

    # Right palm visibility and folded thumb vs extended index
    pose_index = make_hand("Right", thumb_tip_xy=(0.60, 0.55), index_tip_xy=(0.60, 0.25))
    assert poses.is_palm_visible(pose_index.landmarks, "Right") is True
    assert poses.is_finger_extended(pose_index.landmarks, "Right", "index") is True
    assert poses.is_finger_extended(pose_index.landmarks, "Right", "thumb") is False
    assert poses.is_exact_extended_pose(pose_index.landmarks, "Right", ("index",)) is True
    assert poses.is_exact_extended_pose(pose_index.landmarks, "Right", ("index", "middle")) is False
    assert poses.is_exact_pinch(pose_index.landmarks, "Right", ("thumb", "index")) is False

    # Back-of-hand (palm not visible) rejects both poses and pinches
    back_hand = make_hand(
        "Right", palm_visible=False, thumb_tip_xy=(0.60, 0.55), index_tip_xy=(0.60, 0.25)
    )
    assert poses.is_palm_visible(back_hand.landmarks, "Right") is False
    assert poses.is_exact_extended_pose(back_hand.landmarks, "Right", ("index",)) is False

    # Sideways/profile hand (very narrow index-to-pinky palm width) is rejected
    side_lms = list(pose_index.landmarks)
    side_lms[5] = Landmark(0.51, 0.50, 0.0)
    side_lms[17] = Landmark(0.49, 0.50, 0.0)
    assert poses.is_palm_visible(tuple(side_lms), "Right") is False
    assert poses.is_exact_extended_pose(tuple(side_lms), "Right", ("index",)) is False

    # Rotated 45deg clockwise in-plane frontal hand remains visible (supports pinch_wheel)
    rot_lms = list(pose_index.landmarks)
    cos45 = math.sqrt(2.0) / 2.0
    wx, wy = rot_lms[0].x, rot_lms[0].y
    for idx in (5, 9, 13, 17):
        dx = rot_lms[idx].x - wx
        dy = rot_lms[idx].y - wy
        rot_lms[idx] = Landmark(wx + dx * cos45 - dy * cos45, wy + dx * cos45 + dy * cos45, 0.0)
    assert poses.is_palm_visible(tuple(rot_lms), "Right") is True

    # MCP finger-closed boundary: tip between PIP (0.42) and MCP (0.50) counts as extended;
    # at/below MCP (0.52) counts as folded.
    semi_bent = make_hand("Right", thumb_tip_xy=(0.60, 0.55), index_tip_xy=(0.58, 0.46))
    assert poses.is_finger_extended(semi_bent.landmarks, "Right", "index") is True
    assert poses.is_exact_extended_pose(semi_bent.landmarks, "Right", ("index",)) is True

    curled_below_mcp = make_hand(
        "Right",
        thumb_tip_xy=(0.51, 0.60),  # resting near curled middle tip below MCP (0.50)
        index_tip_xy=(0.58, 0.25),
        middle_tip_xy=(0.50, 0.60),
    )
    assert poses.is_finger_extended(curled_below_mcp.landmarks, "Right", "middle") is False
    assert poses.is_exact_extended_pose(curled_below_mcp.landmarks, "Right", ("index",)) is True

    # Pinch geometry + exclusion of third finger joining cluster
    pinch_ti = make_hand("Right", thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.61, 0.45))
    assert poses.is_exact_pinch(pinch_ti.landmarks, "Right", ("thumb", "index")) is True
    assert poses.pinch_group_max_distance(pinch_ti.landmarks, ("thumb", "index")) == pytest.approx(0.01)
    assert poses.is_exact_extended_pose(pinch_ti.landmarks, "Right", ("index",)) is False

    pinch_extra = make_hand(
        "Right",
        thumb_tip_xy=(0.60, 0.45),
        index_tip_xy=(0.61, 0.45),
        middle_tip_xy=(0.615, 0.45),
    )
    assert poses.is_exact_pinch(pinch_extra.landmarks, "Right", ("thumb", "index")) is False
    assert poses.is_exact_pinch(pinch_extra.landmarks, "Right", ("thumb", "index", "middle")) is True

    # Closed-fist angle fallback uses middle MCP when finger list is empty
    angle_fist = poses.compute_group_angle(pose_index.landmarks, ())
    angle_index = poses.compute_group_angle(pose_index.landmarks, ("index",))
    assert math.isfinite(angle_fist) and math.isfinite(angle_index)


def test_movement_trackers_initial_trigger_cooldown_grace_and_validation(
    fake_clock: FakeClock,
) -> None:
    # HoldTriggerTracker triggers at t=0.0 once hold_sec elapses, survives 1 grace frame
    hold = movements.HoldTriggerTracker(
        "pose", hold_sec=0.1, cooldown_sec=0.5, grace_frames=1, clock=fake_clock
    )
    assert hold.evaluate("Right", True) is None
    fake_clock.advance(0.05)
    assert hold.evaluate("Right", False) is None  # grace=1 preserved
    fake_clock.advance(0.07)
    assert hold.evaluate("Right", True) == "pose"
    assert hold.evaluate("Right", True) is None  # must release before re-arming

    # Exceeding grace_frames resets active_since, then cooldown still gates early re-trigger
    assert hold.evaluate("Right", False) is None
    assert hold.evaluate("Right", False) is None
    fake_clock.advance(0.10)
    assert hold.evaluate("Right", True) is None
    fake_clock.advance(0.15)
    assert hold.evaluate("Right", True) is None  # inside 0.5s cooldown from 0.12
    fake_clock.advance(0.40)
    hold.reset("Right")
    assert hold.evaluate("Right", True) is None
    fake_clock.advance(0.12)
    assert hold.evaluate("Right", True) == "pose"

    # WheelMovementTracker handles wrap-around across +/-pi and triggers at t=0.0
    fake_clock.set(0.0)
    wheel = movements.WheelMovementTracker(
        "pinch", angle_threshold=0.25, cooldown_sec=0.5, clock=fake_clock
    )
    assert wheel.evaluate("Right", True, math.pi - 0.1) is None
    assert wheel.evaluate("Right", True, -math.pi + 0.25) == "pinch_wheel_right"
    assert wheel.evaluate("Right", True, 0.0) is None  # cooldown blocks

    # SwipeMovementTracker validates axis & enforces axis-specific thresholds
    fake_clock.set(0.0)
    swipe = movements.SwipeMovementTracker(
        "pinch", step_threshold=0.05, cooldown_sec=0.5, axis="horizontal", clock=fake_clock
    )
    assert swipe.evaluate("Right", True, 0.5, 0.5) is None
    assert swipe.evaluate("Right", True, 0.5, 0.1) is None  # vertical ignored on horizontal
    assert swipe.evaluate("Right", True, 0.4, 0.5) == "pinch_swipe_right"
    assert swipe.evaluate("Right", True, 0.6, 0.5) is None  # cooldown blocks

    swipe_vert = movements.SwipeMovementTracker(
        "pose", step_threshold=0.05, cooldown_sec=0.1, axis="vertical", clock=fake_clock
    )
    assert swipe_vert.evaluate("Left", True, 0.5, 0.5) is None
    fake_clock.advance(0.2)
    assert swipe_vert.evaluate("Left", True, 0.5, 0.6) == "pose_swipe_down"

    with pytest.raises(ValueError, match="Swipe axis"):
        movements.SwipeMovementTracker("pinch", axis="diagonal")


def test_pinch_and_pose_recognizers(fake_clock: FakeClock) -> None:
    assert not hasattr(pose, "PoseWheelGesture")
    for cls in (
        pinch.PinchWheelGesture,
        pinch.PinchSwipeGesture,
        pose.PoseSwipeGesture,
    ):
        assert not hasattr(cls, "evaluate")

    # PinchGesture: click-vs-drag (emits on stationary release after min_pinch_frames)
    pg = pinch.PinchGesture(
        fingers=(1, 1, 0, 0, 0),
        distance_threshold=0.05,
        cooldown_sec=0.5,
        max_move_distance=0.03,
        max_rotation_rad=0.22,
        min_pinch_frames=2,
        max_hold_sec=1.0,
        clock=fake_clock,
    )
    pinched = make_hand("Right", thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.61, 0.45))
    slightly_loose = make_hand("Right", thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.66, 0.45))
    released = make_hand("Right", thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.75, 0.45))

    # 1) Stationary 2-frame tap fires "pinch" cleanly on release at t~0
    assert pg.update(pinched) == (True, None)
    fake_clock.advance(0.03)
    assert pg.update(slightly_loose) == (True, None)  # held inside hysteresis
    fake_clock.advance(0.03)
    active, ev = pg.update(released)
    assert not active and ev is not None and ev.name == "pinch"

    # 2) Rapid second tap inside cooldown does not fire
    fake_clock.advance(0.10)
    assert pg.update(pinched) == (True, None)
    fake_clock.advance(0.03)
    assert pg.update(pinched) == (True, None)
    fake_clock.advance(0.03)
    assert pg.update(released) == (False, None)

    # 3) Single-frame glitch (1 frame < min_pinch_frames) does not fire
    fake_clock.advance(1.0)
    assert pg.update(pinched) == (True, None)
    assert pg.update(released) == (False, None)

    # 4) Entry motion gate blocks rapid wrist translation into pinch
    fake_clock.advance(1.0)
    assert pg.update(make_hand("Right", wrist_xy=(0.50, 0.80), thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.75, 0.45))) == (False, None)
    assert pg.update(make_hand("Right", wrist_xy=(0.40, 0.80), thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.61, 0.45))) == (False, None)

    # 5) Translation during pinch cancels static pinch (prevents pinch before pinch_swipe)
    fake_clock.advance(1.0)
    pg.reset("Right")
    assert pg.update(pinched) == (True, None)
    moved_hand = make_hand(
        "Right", wrist_xy=(0.44, 0.80), thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.61, 0.45)
    )
    assert pg.update(moved_hand) == (False, None)
    assert pg.update(make_hand("Right", wrist_xy=(0.44, 0.80), thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.75, 0.45))) == (False, None)

    # 6) Rotation during pinch cancels static pinch (prevents pinch before pinch_wheel)
    fake_clock.advance(1.0)
    assert pg.update(released) == (False, None)
    assert pg.update(pinched) == (True, None)
    rotated_hand = make_hand("Right", thumb_tip_xy=(0.40, 0.55), index_tip_xy=(0.41, 0.55))
    assert pg.update(rotated_hand) == (False, None)
    assert pg.update(released) == (False, None)

    # 7) Extra finger joining cancels 2-finger static pinch
    fake_clock.advance(1.0)
    assert pg.update(pinched) == (True, None)
    three_finger = make_hand(
        "Right", thumb_tip_xy=(0.60, 0.45), index_tip_xy=(0.61, 0.45), middle_tip_xy=(0.615, 0.45)
    )
    assert pg.update(three_finger) == (False, None)
    assert pg.update(released) == (False, None)

    # 8) Exceeding max_hold_sec cancels tap trigger
    fake_clock.advance(1.0)
    assert pg.update(pinched) == (True, None)
    fake_clock.advance(1.5)
    assert pg.update(pinched) == (False, None)
    assert pg.update(released) == (False, None)

    # PoseGesture + PoseSwipeGesture + PinchSwipeGesture + target_hand filtering
    fake_clock.set(0.0)
    pose_idx = make_hand("Right", thumb_tip_xy=(0.60, 0.55), index_tip_xy=(0.60, 0.25))
    left_idx = make_hand("Left", thumb_tip_xy=(0.40, 0.55), index_tip_xy=(0.42, 0.25))

    pg_pose = pose.PoseGesture(fingers=(0, 1, 0, 0, 0), hold_sec=0.1, clock=fake_clock)
    assert pg_pose.update(pose_idx) == (True, None)
    fake_clock.advance(0.15)
    act_p, ev_p = pg_pose.update(pose_idx)
    assert act_p and ev_p is not None and ev_p.name == "pose"

    psg = pose.PoseSwipeGesture(
        fingers=(0, 1, 0, 0, 0),
        step_threshold=0.04,
        axis="horizontal",
        target_hand="Right",
        clock=fake_clock,
    )
    assert psg.update(left_idx) == (False, None)  # ignored due to target_hand
    assert psg.update(pose_idx) == (True, None)
    fake_clock.advance(0.2)
    moved_right = make_hand(
        "Right", wrist_xy=(0.40, 0.80), thumb_tip_xy=(0.60, 0.55), index_tip_xy=(0.60, 0.25)
    )
    act_s, ev_s = psg.update(moved_right)
    assert act_s and ev_s is not None and ev_s.name == "pose_swipe_right"

    # Empty landmarks safely reset recognizers
    assert psg.update(HandData(label="Right", landmarks=())) == (False, None)


def test_gesture_registry_builds_and_deduplicates() -> None:
    cfg = build_default_config()
    reg = GestureRegistry()
    built = reg.build_for_bindings(cfg.bindings, cfg.gestures)
    assert len(built) == 7
    assert reg.spec_key_for_event("pinch_wheel_right") == "pinch_wheel"
    assert "pose_wheel" not in AXIS_GESTURES
    assert reg.spec_key_for_event("pose_wheel_right") is None

    # Duplicate horizontal axis bindings in same hand deduplicate to 1 recognizer
    bindings = {
        "Right": [
            BindingRule(gesture="pose_swipe_horizontal", action="volume", fingers=("index",)),
            BindingRule(gesture="pose_swipe_right", action="next_track", fingers=("index",)),
        ]
    }
    deduped = reg.build_for_bindings(bindings, GestureConfig())
    assert len(deduped) == 1

    with pytest.raises(ValueError, match="Unknown gesture event"):
        reg.build_for_bindings(
            {"Right": [BindingRule(gesture="unknown_gesture", action="play_pause")]}
        )


def _pinch_hand_pose(wrist_x: float, theta_rad: float, radius: float = 0.35) -> HandData:
    """Builds a Right pinched [thumb, index] hand with exact wrist X and finger angle offset."""
    phi = -math.pi / 2 + theta_rad
    tip_x = wrist_x - radius * math.cos(phi)
    tip_y = 0.80 + radius * math.sin(phi)
    return make_hand(
        "Right",
        wrist_xy=(wrist_x, 0.80),
        thumb_tip_xy=(tip_x - 0.002, tip_y),
        index_tip_xy=(tip_x + 0.002, tip_y),
    )


def test_pinch_wheel_and_swipe_arbiter_disambiguation_and_seamless_switch(
    fake_clock: FakeClock,
) -> None:
    arbiter = pinch.PinchMotionArbiter(
        wheel_entry_threshold=0.22,
        swipe_ref_threshold=0.05,
        swipe_axis="horizontal",
        enabled_hands=frozenset({"Right"}),
        idle_release_sec=0.40,
        clock=fake_clock,
    )
    wheel = pinch.PinchWheelGesture(
        fingers=(1, 1, 0, 0, 0),
        angle_threshold=0.12,
        cooldown_sec=0.12,
        target_hand="Right",
        arbiter=arbiter,
        clock=fake_clock,
    )
    swipe = pinch.PinchSwipeGesture(
        fingers=(1, 1, 0, 0, 0),
        step_threshold=0.05,
        cooldown_sec=0.12,
        axis="horizontal",
        target_hand="Right",
        arbiter=arbiter,
        clock=fake_clock,
    )

    def step_both(hand: HandData) -> tuple[str | None, str | None]:
        _, w_ev = wheel.update(hand)
        _, s_ev = swipe.update(hand)
        return (w_ev.name if w_ev else None, s_ev.name if s_ev else None)

    # 1. Neutral arming frame -> neither fires
    assert step_both(_pinch_hand_pose(wrist_x=0.50, theta_rad=0.0)) == (None, None)

    # Small sub-breakout tilt (0.14 rad > 0.12, < 0.22 entry threshold) does NOT trigger wheel
    fake_clock.advance(0.05)
    assert step_both(_pinch_hand_pose(wrist_x=0.47, theta_rad=0.14)) == (None, None)

    # Rotating past wheel breakout (0.24 rad >= 0.22) with minor drift claims wheel lock
    fake_clock.advance(0.15)
    assert step_both(_pinch_hand_pose(wrist_x=0.485, theta_rad=0.24)) == (
        "pinch_wheel_right",
        None,
    )

    # Once locked to wheel, continuous ticks use configured 0.12 rad AND large lateral drift
    # (> 0.05) cannot trigger swipe
    fake_clock.advance(0.15)
    assert step_both(_pinch_hand_pose(wrist_x=0.42, theta_rad=0.37)) == (
        "pinch_wheel_right",
        None,
    )

    # 2. Hold pinch still across idle_release_sec (0.45s > 0.40s) -> lock returns to neutral
    # without releasing pinch, and both recognizers reanchor to current pose
    fake_clock.advance(0.45)
    held_pose = _pinch_hand_pose(wrist_x=0.42, theta_rad=0.37)
    assert step_both(held_pose) == (None, None)

    # Now slide horizontally to the right (wrist_x 0.42 -> 0.36, dx=0.06 >= 0.05) with natural
    # forearm tilt (d_angle=0.14 > 0.12): swipe claims cleanly without firing wheel
    fake_clock.advance(0.05)
    assert step_both(_pinch_hand_pose(wrist_x=0.36, theta_rad=0.51)) == (
        None,
        "pinch_swipe_right",
    )

    # 3. Follow-through rotation right after swipe lock does NOT fire wheel within 0.40s
    fake_clock.advance(0.15)
    assert step_both(_pinch_hand_pose(wrist_x=0.35, theta_rad=0.82)) == (None, None)

    # 4. Registry auto-wiring pairs shared-finger bindings only on the matching hand
    cfg = build_default_config()
    reg = GestureRegistry()
    built = reg.build_for_bindings(cfg.bindings, cfg.gestures)
    right_wheels = [
        g for g in built if isinstance(g, pinch.PinchWheelGesture) and g.target_hand == "Right"
    ]
    right_swipes = [
        g
        for g in built
        if isinstance(g, pinch.PinchSwipeGesture)
        and g.target_hand == "Right"
        and g.fingers == ("thumb", "index")
    ]
    assert len(right_wheels) == 1 and len(right_swipes) == 1
    assert right_wheels[0]._arbiter is not None
    assert right_wheels[0]._arbiter is right_swipes[0]._arbiter
    assert right_wheels[0]._arbiter.enabled_hands == frozenset({"Right"})

    # Different fingers ([1, 1, 1, 0, 0] vs [1, 1, 0, 0, 0]) do NOT share an arbiter
    disjoint_built = reg.build_for_bindings(
        {
            "Right": [
                BindingRule(gesture="pinch_wheel", action="volume", fingers=("thumb", "index", "middle")),
                BindingRule(gesture="pinch_swipe_horizontal", action="media_track", fingers=("thumb", "index")),
            ]
        },
        cfg.gestures,
    )
    for g in disjoint_built:
        if isinstance(g, (pinch.PinchWheelGesture, pinch.PinchSwipeGesture)):
            assert g._arbiter is None
