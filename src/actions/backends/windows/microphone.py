"""Windows 11 / 10 microphone input actions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Callable, Optional

from src.actions.backends.windows.audio import _warn_once, _with_core_audio_endpoint
from src.actions.base import AxisAction, BaseAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig


def _toggle_mic_mute() -> None:
    """Toggles default Windows capture microphone mute via Core Audio (pycaw)."""

    def _apply(endpoint: object) -> None:
        muted = bool(endpoint.GetMute())  # type: ignore[attr-defined]
        endpoint.SetMute(0 if muted else 1, None)  # type: ignore[attr-defined]

    if not _with_core_audio_endpoint(_apply, capture=True):
        _warn_once(
            "windows-mic-unavailable",
            "Could not toggle Windows microphone mute (no active capture device or pycaw missing).",
        )


class MicMuteAction(BaseAction):
    """Toggles default Windows microphone mute via Core Audio (pycaw)."""

    def __init__(self, *, toggler: Optional[Callable[[], None]] = None) -> None:
        self.label = "MIC MUTE"
        self._toggler = toggler

    def execute(self) -> str:
        toggler = self._toggler or _toggle_mic_mute
        toggler()
        return self.label


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Windows microphone input actions."""
    return {
        "mic_mute": MicMuteAction(),
    }
