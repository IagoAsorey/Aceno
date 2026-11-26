"""Core data contracts and pipeline orchestration engine."""

from __future__ import annotations

from typing import Any

from src.core.types import (
    AXIS_GESTURES,
    FINGER_NAMES,
    ActionFeedback,
    FrameData,
    FrameSnapshot,
    GestureEvent,
    HandData,
    Landmark,
    normalize_fingers,
)

__all__ = [
    "AXIS_GESTURES",
    "ActionFeedback",
    "FINGER_NAMES",
    "FrameData",
    "FrameSnapshot",
    "GestureEngine",
    "GestureEvent",
    "HandData",
    "Landmark",
    "build_engine",
    "normalize_fingers",
]


def __getattr__(name: str) -> Any:
    if name in ("GestureEngine", "build_engine"):
        from src.core import engine

        return getattr(engine, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
