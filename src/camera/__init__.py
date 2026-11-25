"""Video capture sources package."""

from __future__ import annotations

from typing import Any

from src.camera.base import FrameSource

__all__ = ["FrameSource", "OpenCVCamera"]


def __getattr__(name: str) -> Any:
    if name == "OpenCVCamera":
        from src.camera.opencv import OpenCVCamera

        return OpenCVCamera
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
