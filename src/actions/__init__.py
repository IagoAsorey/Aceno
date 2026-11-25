"""Modular system actions and OS backend registry package."""

from src.actions.backends.omarchy import (
    BrightnessAction,
    MediaNextAction,
    MediaPlayPauseAction,
    MediaPreviousAction,
    OmarchyActionBackend,
    VolumeAction,
)
from src.actions.base import ActionBackend, BaseAction, CommandAction
from src.actions.registry import ActionBackendRegistry, create_actions

__all__ = [
    "ActionBackend",
    "ActionBackendRegistry",
    "BaseAction",
    "BrightnessAction",
    "CommandAction",
    "MediaNextAction",
    "MediaPlayPauseAction",
    "MediaPreviousAction",
    "OmarchyActionBackend",
    "VolumeAction",
    "create_actions",
]
