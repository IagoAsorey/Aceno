"""Modular system actions and OS backend registry package."""

from src.actions.backends.omarchy import (
    BrightnessAction,
    MediaNextPreviousAction,
    MediaPlayPauseAction,
    MicMuteAction,
    NightlightToggleAction,
    OmarchyActionBackend,
    VolumeAction,
    VolumeMuteAction,
    WindowCloseAction,
    WindowFloatToggleAction,
    WindowFullscreenAction,
    WorkspaceSwitchAction,
)
from src.actions.base import (
    ActionBackend,
    AxisAction,
    AxisCommandAction,
    BaseAction,
    CallbackAction,
    CommandAction,
)
from src.actions.registry import ActionBackendRegistry, create_actions

__all__ = [
    "ActionBackend",
    "ActionBackendRegistry",
    "AxisAction",
    "AxisCommandAction",
    "BaseAction",
    "BrightnessAction",
    "CallbackAction",
    "CommandAction",
    "MediaNextPreviousAction",
    "MediaPlayPauseAction",
    "MicMuteAction",
    "NightlightToggleAction",
    "OmarchyActionBackend",
    "VolumeAction",
    "VolumeMuteAction",
    "WindowCloseAction",
    "WindowFloatToggleAction",
    "WindowFullscreenAction",
    "WorkspaceSwitchAction",
    "create_actions",
]
