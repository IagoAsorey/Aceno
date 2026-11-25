"""Hand landmark detection backends package."""

from __future__ import annotations

from typing import Any

from src.detection.base import HandDetectorBackend

__all__ = ["HandDetectorBackend", "MediaPipeHandDetector"]


def __getattr__(name: str) -> Any:
    if name == "MediaPipeHandDetector":
        from src.detection.mediapipe import MediaPipeHandDetector

        return MediaPipeHandDetector
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
