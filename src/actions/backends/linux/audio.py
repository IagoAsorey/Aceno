"""Cross-distro Linux audio output and media playback actions."""

from __future__ import annotations

import re
import shutil
import subprocess
import threading
from typing import TYPE_CHECKING, Callable, Optional

from src.actions.backends.linux.providers import (
    get_provider_preference,
    resolve_cli_provider,
    warn_once,
)
from src.actions.base import (
    ActionStepSpec,
    AxisAction,
    AxisCommandAction,
    BaseAction,
    CommandAction,
)

if TYPE_CHECKING:
    from src.config.schema import ActionConfig

AUDIO_PROVIDERS: tuple[str, ...] = ("wpctl", "pactl", "amixer")
MEDIA_PROVIDERS: tuple[str, ...] = ("playerctl", "gdbus", "dbus-send")
MEDIA_PROVIDER_ALIASES: dict[str, tuple[str, ...]] = {
    "dbus": ("gdbus", "dbus-send"),
    "mpris": ("gdbus", "dbus-send"),
}

_MPRIS_NAME_RE = re.compile(r"org\.mpris\.MediaPlayer2\.[A-Za-z0-9_.-]+")
_MPRIS_OBJECT_PATH = "/org/mpris/MediaPlayer2"
_MPRIS_PLAYER_IFACE = "org.mpris.MediaPlayer2.Player"
_MPRIS_STATE_LOCK = threading.Lock()
_LAST_MPRIS_PLAYER: Optional[str] = None


def _volume_command_spec(provider: str, step: int) -> tuple[str, list[str], list[str]]:
    """Returns (binary_name, positive_args, negative_args) for a Linux audio provider."""
    if provider == "wpctl":
        return (
            "wpctl",
            ["set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", f"{step}%+"],
            ["set-volume", "@DEFAULT_AUDIO_SINK@", f"{step}%-"],
        )
    if provider == "pactl":
        return (
            "pactl",
            ["set-sink-volume", "@DEFAULT_SINK@", f"+{step}%"],
            ["set-sink-volume", "@DEFAULT_SINK@", f"-{step}%"],
        )
    if provider == "amixer":
        return (
            "amixer",
            ["set", "Master", f"{step}%+"],
            ["set", "Master", f"{step}%-"],
        )
    raise ValueError(f"Unsupported Linux audio provider '{provider}'.")


def _volume_mute_command_spec(provider: str) -> tuple[str, list[str]]:
    """Returns (binary_name, args) for toggling audio output mute."""
    if provider == "wpctl":
        return ("wpctl", ["set-mute", "@DEFAULT_AUDIO_SINK@", "toggle"])
    if provider == "pactl":
        return ("pactl", ["set-sink-mute", "@DEFAULT_SINK@", "toggle"])
    if provider == "amixer":
        return ("amixer", ["set", "Master", "toggle"])
    raise ValueError(f"Unsupported Linux audio provider '{provider}'.")


def _resolve_audio_provider(preference: str = "auto") -> str:
    """Resolves the Linux audio CLI provider with PipeWire -> PulseAudio -> ALSA fallback."""
    resolved = resolve_cli_provider(preference, AUDIO_PROVIDERS, category="audio")
    if resolved is None:
        warn_once(
            "linux-audio-missing",
            "No supported Linux audio CLI found (tried: wpctl, pactl, amixer).",
        )
        return "wpctl"
    return resolved


def _resolve_media_provider(preference: str = "auto") -> str:
    """Resolves the Linux media provider with playerctl -> gdbus/dbus-send MPRIS fallback."""
    resolved = resolve_cli_provider(
        preference,
        MEDIA_PROVIDERS,
        category="media",
        aliases=MEDIA_PROVIDER_ALIASES,
    )
    if resolved is None:
        warn_once(
            "linux-media-missing",
            "No supported Linux media CLI found (tried: playerctl, gdbus, dbus-send).",
        )
        return "playerctl"
    return resolved


def _list_mpris_players(binary_path: str, provider: str) -> list[str]:
    """Queries the session D-Bus for active org.mpris.MediaPlayer2.* bus names."""
    if provider == "gdbus":
        cmd = [
            binary_path,
            "call",
            "--session",
            "--dest",
            "org.freedesktop.DBus",
            "--object-path",
            "/org/freedesktop/DBus",
            "--method",
            "org.freedesktop.DBus.ListNames",
        ]
    else:
        cmd = [
            binary_path,
            "--session",
            "--print-reply",
            "--dest=org.freedesktop.DBus",
            "/org/freedesktop/DBus",
            "org.freedesktop.DBus.ListNames",
        ]

    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=1.5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    if completed.returncode != 0:
        return []

    # Preserve discovery order while deduplicating.
    return list(dict.fromkeys(_MPRIS_NAME_RE.findall(completed.stdout)))


def _query_mpris_property(
    binary_path: str, provider: str, player: str, prop: str
) -> str:
    """Reads a single org.mpris.MediaPlayer2.Player D-Bus property as text."""
    if provider == "gdbus":
        cmd = [
            binary_path,
            "call",
            "--session",
            "--dest",
            player,
            "--object-path",
            _MPRIS_OBJECT_PATH,
            "--method",
            "org.freedesktop.DBus.Properties.Get",
            _MPRIS_PLAYER_IFACE,
            prop,
        ]
    else:
        cmd = [
            binary_path,
            "--session",
            "--print-reply",
            f"--dest={player}",
            _MPRIS_OBJECT_PATH,
            "org.freedesktop.DBus.Properties.Get",
            f"string:{_MPRIS_PLAYER_IFACE}",
            f"string:{prop}",
        ]
    try:
        completed = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=1.0,
            check=False,
        )
        return completed.stdout if completed.returncode == 0 else ""
    except (OSError, subprocess.SubprocessError):
        return ""


def _parse_playback_status(stdout: str) -> str:
    """Extracts Playing / Paused / Stopped from gdbus or dbus-send output."""
    if "Playing" in stdout:
        return "Playing"
    if "Paused" in stdout:
        return "Paused"
    if "Stopped" in stdout:
        return "Stopped"
    return ""


def _select_mpris_player(binary_path: str, provider: str) -> Optional[str]:
    """Selects the best MPRIS player: Playing -> last Paused -> Paused -> last -> CanPlay -> first."""
    players = _list_mpris_players(binary_path, provider)
    if not players:
        return None
    if len(players) == 1:
        return players[0]

    statuses: dict[str, str] = {}
    for player in players:
        status = _parse_playback_status(
            _query_mpris_property(binary_path, provider, player, "PlaybackStatus")
        )
        statuses[player] = status
        if status == "Playing":
            return player

    with _MPRIS_STATE_LOCK:
        last_player = _LAST_MPRIS_PLAYER

    if last_player in players and statuses.get(last_player) == "Paused":
        return last_player

    for player in players:
        if statuses.get(player) == "Paused":
            return player

    if last_player in players:
        return last_player

    for player in players:
        can_play = _query_mpris_property(binary_path, provider, player, "CanPlay")
        if "true" in can_play.lower():
            return player

    return players[0]


def _send_mpris_method(binary_path: str, provider: str, method: str) -> None:
    """Dispatches an MPRIS Player method (PlayPause/Next/Previous) via D-Bus."""
    global _LAST_MPRIS_PLAYER

    player = _select_mpris_player(binary_path, provider)
    if not player:
        return

    with _MPRIS_STATE_LOCK:
        _LAST_MPRIS_PLAYER = player

    if provider == "gdbus":
        cmd = [
            binary_path,
            "call",
            "--session",
            "--dest",
            player,
            "--object-path",
            _MPRIS_OBJECT_PATH,
            "--method",
            f"{_MPRIS_PLAYER_IFACE}.{method}",
        ]
    else:
        cmd = [
            binary_path,
            "--session",
            "--type=method_call",
            f"--dest={player}",
            _MPRIS_OBJECT_PATH,
            f"{_MPRIS_PLAYER_IFACE}.{method}",
        ]

    try:
        subprocess.run(
            cmd,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=1.5,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        pass


class VolumeAction(AxisCommandAction):
    """Adjusts Linux system audio output volume via wpctl, pactl, or amixer."""

    def __init__(self, step: int = 10, provider: str = "auto") -> None:
        if step <= 0:
            raise ValueError(f"Volume step must be positive, got {step}")
        self.step = step
        self.provider = _resolve_audio_provider(provider)
        self.step_spec = ActionStepSpec(default=step, min_value=1, max_value=50, unit="%")
        binary_name, pos_args, neg_args = _volume_command_spec(self.provider, step)
        super().__init__(
            binary_name=binary_name,
            positive_args=pos_args,
            negative_args=neg_args,
            positive_label="VOLUME +",
            negative_label="VOLUME -",
        )

    def with_step(self, step: int) -> VolumeAction:
        """Returns a VolumeAction configured with a per-binding step percentage."""
        return VolumeAction(step=step, provider=self.provider)


class VolumeMuteAction(CommandAction):
    """Toggles Linux system audio output mute via wpctl, pactl, or amixer."""

    def __init__(self, provider: str = "auto") -> None:
        self.provider = _resolve_audio_provider(provider)
        binary_name, args = _volume_mute_command_spec(self.provider)
        super().__init__(
            binary_name=binary_name,
            args=args,
            label="VOLUME MUTE",
        )


class MediaControlAction(BaseAction):
    """Executes a Linux media control action via playerctl or native D-Bus MPRIS."""

    _PLAYERCTL_ARGS: dict[str, str] = {
        "PlayPause": "play-pause",
        "Next": "next",
        "Previous": "previous",
    }

    def __init__(
        self,
        mpris_method: str,
        label: str,
        provider: str = "auto",
        *,
        run_async: bool = True,
    ) -> None:
        if mpris_method not in self._PLAYERCTL_ARGS:
            raise ValueError(f"Unsupported MPRIS method '{mpris_method}'.")
        self.mpris_method = mpris_method
        self.label = label
        self.provider = _resolve_media_provider(provider)
        self._run_async = run_async
        self._command_action: Optional[CommandAction] = None
        self.binary_name = self.provider
        self.binary_path: Optional[str] = None
        self.args: tuple[str, ...] = ()

        if self.provider == "playerctl":
            cmd_arg = self._PLAYERCTL_ARGS[mpris_method]
            self._command_action = CommandAction(
                binary_name="playerctl",
                args=[cmd_arg],
                label=label,
            )
            self.binary_path = self._command_action.binary_path
            self.args = self._command_action.args
        else:
            self.binary_path = shutil.which(self.provider)
            if not self.binary_path:
                warn_once(
                    f"missing-bin-{self.provider}",
                    f"'{self.provider}' not found in PATH.",
                )

    def execute(self) -> str:
        """Dispatches the media command without blocking the main gesture loop."""
        if self._command_action is not None:
            return self._command_action.execute()

        if self.binary_path:
            if self._run_async:
                threading.Thread(
                    target=_send_mpris_method,
                    args=(self.binary_path, self.provider, self.mpris_method),
                    daemon=True,
                ).start()
            else:
                _send_mpris_method(self.binary_path, self.provider, self.mpris_method)
        return self.label


class MediaPlayPauseAction(MediaControlAction):
    """Toggles media playback (Play/Pause) via playerctl or D-Bus MPRIS."""

    def __init__(self, provider: str = "auto", *, run_async: bool = True) -> None:
        super().__init__(
            mpris_method="PlayPause",
            label="PLAY / PAUSE",
            provider=provider,
            run_async=run_async,
        )


class MediaNextPreviousAction(AxisAction):
    """Skips to the next or previous media track via playerctl or D-Bus MPRIS."""

    def __init__(self, provider: str = "auto", *, run_async: bool = True) -> None:
        self.provider = _resolve_media_provider(provider)
        self.positive = MediaControlAction(
            mpris_method="Next",
            label="NEXT TRACK",
            provider=self.provider,
            run_async=run_async,
        )
        self.negative = MediaControlAction(
            mpris_method="Previous",
            label="PREV TRACK",
            provider=self.provider,
            run_async=run_async,
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers cross-distro Linux output audio and media playback actions."""
    audio_pref = get_provider_preference(action_cfg, "audio")
    media_pref = get_provider_preference(action_cfg, "media")
    volume = VolumeAction(step=action_cfg.volume_step, provider=audio_pref)
    media_track = MediaNextPreviousAction(provider=media_pref)
    return {
        "volume": volume,
        "volume_up": volume.positive,
        "volume_down": volume.negative,
        "volume_mute": VolumeMuteAction(provider=audio_pref),
        "play_pause": MediaPlayPauseAction(provider=media_pref),
        "media_track": media_track,
        "next_track": media_track.positive,
        "previous_track": media_track.negative,
    }
