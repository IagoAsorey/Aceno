"""Base contracts for image frame pre-processing and landmark post-processing."""

from __future__ import annotations

from abc import ABC, abstractmethod

from src.core.types import FrameData, HandData


class FrameProcessor(ABC):
    """Transforms a captured video frame before hand detection."""

    @abstractmethod
    def process(self, frame: FrameData) -> FrameData:
        """Processes and returns the updated FrameData."""


class LandmarkProcessor(ABC):
    """Post-processes detected hand landmarks before gesture evaluation."""

    @abstractmethod
    def process(self, hands: list[HandData]) -> list[HandData]:
        """Filters, smooths, or transforms detected hands."""

    def reset(self, hand_label: str) -> None:
        """Resets any stateful per-hand filter buffers when a hand leaves the frame."""
