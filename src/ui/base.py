"""Base contract for preview / HUD visualizers."""

from __future__ import annotations

from abc import ABC, abstractmethod

from src.core.types import FrameSnapshot


class BaseVisualizer(ABC):
    """Abstract interface for rendering frame snapshots and HUD feedback."""

    @abstractmethod
    def render(self, snapshot: FrameSnapshot) -> bool:
        """Renders the given snapshot.

        Returns:
            True if the user requested to exit, False otherwise.
        """

    @abstractmethod
    def close(self) -> None:
        """Releases any UI / window resources."""
