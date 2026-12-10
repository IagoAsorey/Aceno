"""Static hand pose evaluation and geometry helpers."""

from __future__ import annotations

import math
from typing import Any, Sequence

from src.config.writer import normalize_fingers
from src.core.types import FINGER_NAMES, Landmark

# MediaPipe landmark indices for fingertips and palm-base MCP joints
FINGER_TIPS: dict[str, int] = {
    "thumb": 4,
    "index": 8,
    "middle": 12,
    "ring": 16,
    "pinky": 20,
}
FINGER_MCPS: dict[str, int] = {
    "index": 5,
    "middle": 9,
    "ring": 13,
    "pinky": 17,
}

_WRIST = 0
_MIDDLE_MCP = 9
_FINGER_ORDER: dict[str, int] = {name: i for i, name in enumerate(FINGER_NAMES)}


def _ensure_finger_tuple(fingers: Any) -> tuple[str, ...]:
    """Fast-paths already-canonical finger tuples and normalizes all other inputs."""
    if isinstance(fingers, tuple):
        prev_idx = -1
        canonical = True
        for item in fingers:
            idx = _FINGER_ORDER.get(item) if isinstance(item, str) else None
            if idx is None or idx <= prev_idx:
                canonical = False
                break
            prev_idx = idx
        if canonical:
            return fingers
    return normalize_fingers(fingers)


def is_palm_visible(
    hand_landmarks: Sequence[Landmark],
    hand_label: str,
    min_facing_ratio: float = 0.25,
) -> bool:
    """Returns True if the palm is facing clearly toward the camera (not sideways or flipped)."""
    wrist = hand_landmarks[_WRIST]
    index_mcp = hand_landmarks[5]
    middle_mcp = hand_landmarks[_MIDDLE_MCP]
    pinky_mcp = hand_landmarks[17]

    palm_size = math.hypot(middle_mcp.x - wrist.x, middle_mcp.y - wrist.y)
    if palm_size <= 1e-6:
        return False

    # Scale- and in-plane-roll-invariant signed palm area relative to palm_size^2.
    # Rejects flipped backs (< 0) and sideways/profile hands (< min_facing_ratio).
    v_idx_x = index_mcp.x - wrist.x
    v_idx_y = index_mcp.y - wrist.y
    v_pky_x = pinky_mcp.x - wrist.x
    v_pky_y = pinky_mcp.y - wrist.y

    if hand_label == "Right":
        signed_area = v_pky_x * v_idx_y - v_pky_y * v_idx_x
    else:
        signed_area = v_idx_x * v_pky_y - v_idx_y * v_pky_x

    return (signed_area / (palm_size * palm_size)) >= min_facing_ratio


def is_finger_extended(
    hand_landmarks: Sequence[Landmark], hand_label: str, finger_name: str
) -> bool:
    """Returns True if the specified finger is extended outward."""
    if finger_name == "thumb":
        thumb_tip_x = hand_landmarks[4].x
        thumb_ip_x = hand_landmarks[3].x
        return (
            thumb_tip_x > thumb_ip_x
            if hand_label == "Right"
            else thumb_tip_x < thumb_ip_x
        )

    tip_idx = FINGER_TIPS[finger_name]
    mcp_idx = FINGER_MCPS[finger_name]
    return hand_landmarks[tip_idx].y < hand_landmarks[mcp_idx].y


def is_exact_extended_pose(
    hand_landmarks: Sequence[Landmark],
    hand_label: str,
    fingers: Any = (0, 1, 0, 0, 0),
    pinch_exclusion_threshold: float = 0.05,
) -> bool:
    """Returns True if the palm faces the camera, ONLY the specified fingers are extended,
    and no raised finger is pinched against the thumb.
    """
    if not is_palm_visible(hand_landmarks, hand_label):
        return False

    # Exclude active pinches against non-curled fingers so folded thumbs over curled
    # fingers do not falsely block static poses.
    thumb_pt = hand_landmarks[FINGER_TIPS["thumb"]]
    for f_name in ("index", "middle", "ring", "pinky"):
        pt = hand_landmarks[FINGER_TIPS[f_name]]
        if pt.y >= hand_landmarks[FINGER_MCPS[f_name]].y:
            continue
        if math.hypot(thumb_pt.x - pt.x, thumb_pt.y - pt.y) <= pinch_exclusion_threshold:
            return False

    selected = set(_ensure_finger_tuple(fingers))
    for name in FINGER_NAMES:
        is_ext = is_finger_extended(hand_landmarks, hand_label, name)
        if name in selected and not is_ext:
            return False
        if name not in selected and is_ext:
            return False
    return True


def compute_group_angle(
    hand_landmarks: Sequence[Landmark], fingers: Sequence[str]
) -> float:
    """Computes the rotation angle (in radians) of the active fingers relative to the wrist.

    Angle increases when rotating clockwise (to the right) from the user's perspective,
    and decreases when rotating counter-clockwise (to the left).
    """
    wrist = hand_landmarks[_WRIST]
    if fingers:
        indices = [FINGER_TIPS[f] for f in fingers]
        target_x = sum(hand_landmarks[i].x for i in indices) / len(indices)
        target_y = sum(hand_landmarks[i].y for i in indices) / len(indices)
    else:
        # Fallback for 0 extended fingers ([0, 0, 0, 0, 0] closed fist): use middle MCP
        knuckle = hand_landmarks[_MIDDLE_MCP]
        target_x = knuckle.x
        target_y = knuckle.y

    # In the unflipped camera frame, user's physical right corresponds to smaller X
    dx = wrist.x - target_x
    dy = target_y - wrist.y
    return math.atan2(dy, dx)


def pinch_group_max_distance(
    hand_landmarks: Sequence[Landmark],
    fingers: Any = ("thumb", "index"),
) -> float:
    """Returns the maximum 2D distance between the reference finger and all other selected fingers."""
    selected = _ensure_finger_tuple(fingers)
    if len(selected) < 2:
        return 0.0

    ref_name = "thumb" if "thumb" in selected else selected[0]
    ref_pt = hand_landmarks[FINGER_TIPS[ref_name]]
    return max(
        math.hypot(
            ref_pt.x - hand_landmarks[FINGER_TIPS[f]].x,
            ref_pt.y - hand_landmarks[FINGER_TIPS[f]].y,
        )
        for f in selected
        if f != ref_name
    )


def is_exact_pinch(
    hand_landmarks: Sequence[Landmark],
    hand_label: str,
    fingers: Any = ("thumb", "index"),
    distance_threshold: float = 0.05,
) -> bool:
    """Returns True if and only if the exact specified fingers are pinched together.

    All fingers in `fingers` must be within `distance_threshold` of the reference finger,
    and every non-selected finger must stay separated from all pinched fingers.
    """
    if not is_palm_visible(hand_landmarks, hand_label):
        return False

    selected = _ensure_finger_tuple(fingers)
    if len(selected) < 2:
        return False

    ref_name = "thumb" if "thumb" in selected else selected[0]
    ref_pt = hand_landmarks[FINGER_TIPS[ref_name]]
    other_selected = [f for f in selected if f != ref_name]

    # 1. Inclusion check: all required fingers must touch the reference finger
    for f in other_selected:
        pt = hand_landmarks[FINGER_TIPS[f]]
        if math.hypot(ref_pt.x - pt.x, ref_pt.y - pt.y) > distance_threshold:
            return False

    # 2. Strict exclusion check: no unselected finger may join the pinch cluster
    excluded = [f for f in FINGER_NAMES if f not in selected]
    exclusion_ref_threshold = distance_threshold * 1.25
    for g in excluded:
        g_pt = hand_landmarks[FINGER_TIPS[g]]
        if math.hypot(ref_pt.x - g_pt.x, ref_pt.y - g_pt.y) <= exclusion_ref_threshold:
            return False
        for f in other_selected:
            f_pt = hand_landmarks[FINGER_TIPS[f]]
            if math.hypot(f_pt.x - g_pt.x, f_pt.y - g_pt.y) <= distance_threshold:
                return False

    return True
