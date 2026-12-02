"""Optional real-time OpenCV camera preview and HUD rendering module."""

from __future__ import annotations

import time
from typing import Optional

import cv2
import numpy as np

from src.config.schema import UIConfig
from src.core.types import FrameSnapshot, HandData
from src.ui.base import BaseVisualizer

# Standard 21-landmark hand skeletal topology (decoupled from MediaPipe)
HAND_CONNECTIONS: tuple[tuple[int, int], ...] = (
    # Thumb
    (0, 1), (1, 2), (2, 3), (3, 4),
    # Index finger
    (0, 5), (5, 6), (6, 7), (7, 8),
    # Middle finger
    (0, 9), (9, 10), (10, 11), (11, 12),
    # Ring finger
    (0, 13), (13, 14), (14, 15), (15, 16),
    # Pinky finger
    (0, 17), (17, 18), (18, 19), (19, 20),
    # Palm base
    (5, 9), (9, 13), (13, 17),
)

_FINGERTIP_INDICES: frozenset[int] = frozenset((4, 8, 12, 16, 20))

# Aceno brand hand colors in BGR: (idle_bone_bgr, accent_bgr)
_HAND_PALETTE_BGR: dict[str, tuple[tuple[int, int, int], tuple[int, int, int]]] = {
    "Left": ((138, 130, 215), (94, 82, 240)),      # Crimson (#F0525E)
    "Right": ((230, 175, 135), (255, 140, 74)),    # Cobalt (#4A8CFF)
}
_DEFAULT_HAND_COLORS_BGR: tuple[tuple[int, int, int], tuple[int, int, int]] = (
    (235, 150, 175),
    (246, 92, 139),                                # Violet (#8B5CF6)
)
_HUD_TEXT_LIGHT_BGR: tuple[int, int, int] = (249, 243, 241)   # #F1F3F9
_HUD_TEXT_SHADOW_BGR: tuple[int, int, int] = (21, 16, 14)     # #0E1015


def _draw_outlined_text(
    frame: np.ndarray,
    text: str,
    org: tuple[int, int],
    color: tuple[int, int, int],
    font_scale: float = 0.55,
) -> None:
    """Draws anti-aliased HUD text with a subtle dark outline for webcam contrast."""
    cv2.putText(
        frame,
        text,
        org,
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        _HUD_TEXT_SHADOW_BGR,
        4,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame,
        text,
        org,
        cv2.FONT_HERSHEY_SIMPLEX,
        font_scale,
        color,
        2,
        cv2.LINE_AA,
    )


def render_annotated_frame(
    snapshot: FrameSnapshot, now: Optional[float] = None
) -> np.ndarray:
    """Draws hand skeletons, mirror flip, and HUD text overlays onto a BGR frame copy."""
    current_time = time.monotonic() if now is None else now
    frame = snapshot.frame_bgr.copy()
    frame_h, frame_w, _ = frame.shape

    # 1. Draw skeletal landmarks on the unflipped frame so coordinates match 1:1
    for hand in snapshot.hands:
        OpenCVVisualizer._draw_hand_skeleton(
            frame, hand, is_active=(hand.label in snapshot.active_hands)
        )

    # 2. Flip the frame horizontally for a natural mirror preview
    frame = cv2.flip(frame, 1)

    # 3. Draw text overlays after flipping so text is readable (not mirrored)
    for hand in snapshot.hands:
        if not hand.landmarks:
            continue
        wrist_px_x = int((1.0 - hand.landmarks[0].x) * frame_w)
        wrist_px_y = int(hand.landmarks[0].y * frame_h)
        is_active = hand.label in snapshot.active_hands
        idle_color, accent_color = _HAND_PALETTE_BGR.get(
            hand.label, _DEFAULT_HAND_COLORS_BGR
        )
        status_color = accent_color if is_active else idle_color

        base_x = max(10, wrist_px_x - 60)
        base_y = min(frame_h - 35, wrist_px_y + 25)
        _draw_outlined_text(frame, hand.label, (base_x, base_y), status_color)

        feedback = snapshot.feedback.get(hand.label)
        if (
            feedback is not None
            and feedback.text
            and (current_time - feedback.timestamp) <= snapshot.hud_feedback_duration_sec
        ):
            _draw_outlined_text(
                frame,
                feedback.text,
                (base_x, min(frame_h - 10, base_y + 22)),
                _HUD_TEXT_LIGHT_BGR,
            )

    return frame


class OpenCVVisualizer(BaseVisualizer):
    """Renders hand landmarks, skeletal connections, and HUD status overlays via OpenCV."""

    def __init__(
        self,
        ui_cfg: Optional[UIConfig] = None,
        *,
        window_name: Optional[str] = None,
    ) -> None:
        cfg = ui_cfg or UIConfig()
        self.window_name = cfg.window_name if window_name is None else window_name

    @staticmethod
    def _draw_hand_skeleton(
        frame: np.ndarray, hand: HandData, *, is_active: bool = False
    ) -> None:
        """Draws skeletal connections and landmark keypoints onto an unflipped BGR frame."""
        frame_h, frame_w, _ = frame.shape
        idle_color, accent_color = _HAND_PALETTE_BGR.get(
            hand.label, _DEFAULT_HAND_COLORS_BGR
        )
        bone_color = accent_color if is_active else idle_color

        points: list[tuple[int, int]] = [
            (int(lm.x * frame_w), int(lm.y * frame_h)) for lm in hand.landmarks
        ]

        for start_idx, end_idx in HAND_CONNECTIONS:
            if start_idx < len(points) and end_idx < len(points):
                cv2.line(
                    frame,
                    points[start_idx],
                    points[end_idx],
                    bone_color,
                    2,
                    cv2.LINE_AA,
                )

        for idx, pt in enumerate(points):
            if idx in _FINGERTIP_INDICES:
                cv2.circle(frame, pt, 6, accent_color, -1, cv2.LINE_AA)
                cv2.circle(frame, pt, 2, _HUD_TEXT_LIGHT_BGR, -1, cv2.LINE_AA)
            else:
                cv2.circle(frame, pt, 3, accent_color, -1, cv2.LINE_AA)

    def render(self, snapshot: FrameSnapshot) -> bool:
        """Draws hand skeletons and HUD indicators onto the frame and updates the window."""
        frame = render_annotated_frame(snapshot)

        cv2.imshow(self.window_name, frame)
        key = cv2.waitKey(1) & 0xFF
        if key in (27, ord("q")):
            return True

        # Exit cleanly if the window was closed via the window manager
        return cv2.getWindowProperty(self.window_name, cv2.WND_PROP_VISIBLE) < 1

    def close(self) -> None:
        """Closes all OpenCV highgui windows."""
        cv2.destroyAllWindows()
