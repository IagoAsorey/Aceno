"""Base contract for hand landmark detector backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from types import TracebackType
from typing import Any

from src.core.types import HandData


class HandDetectorBackend(ABC):
    """Abstract interface for hand landmark detection backends."""

    @abstractmethod
    def detect(self, frame_rgb: Any) -> list[HandData]:
        """Detects hands in an RGB image frame and returns normalized HandData."""

    def close(self) -> None:
        """Releases any underlying detector resources."""

    def __enter__(self) -> HandDetectorBackend:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc_val: BaseException | None,
        exc_tb: TracebackType | None,
    ) -> None:
        self.close()
