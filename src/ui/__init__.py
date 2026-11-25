"""Preview UI / HUD visualizers package."""

from __future__ import annotations

from typing import Any

from src.ui.base import BaseVisualizer

__all__ = ["BaseVisualizer", "OpenCVVisualizer"]


def __getattr__(name: str) -> Any:
    if name == "OpenCVVisualizer":
        from src.ui.opencv_hud import OpenCVVisualizer

        return OpenCVVisualizer
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
