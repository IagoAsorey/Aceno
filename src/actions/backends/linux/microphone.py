"""Cross-distro Linux microphone input actions."""

from __future__ import annotations

from typing import TYPE_CHECKING

from src.actions.backends.linux.providers import (
    get_provider_preference,
    resolve_cli_provider,
    warn_once,
)
from src.actions.base import AxisAction, BaseAction, CommandAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig

MIC_PROVIDERS: tuple[str, ...] = ("wpctl", "pactl", "amixer")


def _mic_mute_command_spec(provider: str) -> tuple[str, list[str]]:
    """Returns (binary_name, args) for toggling default microphone mute."""
    if provider == "wpctl":
        return ("wpctl", ["set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle"])
    if provider == "pactl":
        return ("pactl", ["set-source-mute", "@DEFAULT_SOURCE@", "toggle"])
    if provider == "amixer":
        return ("amixer", ["set", "Capture", "toggle"])
    raise ValueError(f"Unsupported Linux microphone provider '{provider}'.")


def _resolve_mic_provider(preference: str = "auto") -> str:
    """Resolves the Linux microphone CLI provider with PipeWire -> PulseAudio -> ALSA fallback."""
    resolved = resolve_cli_provider(preference, MIC_PROVIDERS, category="microphone")
    if resolved is None:
        warn_once(
            "linux-mic-missing",
            "No supported Linux microphone CLI found (tried: wpctl, pactl, amixer).",
        )
        return "wpctl"
    return resolved


class MicMuteAction(CommandAction):
    """Toggles Linux microphone mute via wpctl, pactl, or amixer."""

    def __init__(self, provider: str = "auto") -> None:
        self.provider = _resolve_mic_provider(provider)
        binary_name, args = _mic_mute_command_spec(self.provider)
        super().__init__(
            binary_name=binary_name,
            args=args,
            label="MIC MUTE",
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers cross-distro Linux microphone input actions."""
    pref = get_provider_preference(
        action_cfg,
        "microphone",
        default=get_provider_preference(action_cfg, "audio"),
    )
    return {
        "mic_mute": MicMuteAction(provider=pref),
    }
