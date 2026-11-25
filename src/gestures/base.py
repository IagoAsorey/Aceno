"""Base interface for hand gesture recognizers."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Optional

from src.core.types import GestureEvent, HandData


class BaseGesture(ABC):
    """Base interface for all hand gesture recognizers."""

    @abstractmethod
    def update(self, hand: HandData) -> tuple[bool, Optional[GestureEvent]]:
        """Evaluates a detected hand for the current frame.

        Returns:
            A tuple of (is_pose_active, triggered_gesture_event).
        """

    @abstractmethod
    def reset(self, hand_label: str) -> None:
        """Resets internal tracking state when a hand leaves the frame."""
