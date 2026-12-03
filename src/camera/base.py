"""Base contract for video frame capture sources."""

from __future__ import annotations

from abc import ABC, abstractmethod
from types import TracebackType
from typing import Optional

from src.core.types import FrameData


class FrameSource(ABC):
    """Abstract interface for video capture sources (webcam, video file, mock)."""

    @abstractmethod
    def open(self) -> None:
        """Opens the underlying video capture stream."""

    @abstractmethod
    def read(self) -> Optional[FrameData]:
        """Reads the next frame, or returns None when no frame is available."""

    @abstractmethod
    def close(self) -> None:
        """Releases underlying capture resources."""

    def __enter__(self) -> FrameSource:
        self.open()
        return self

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        self.close()
