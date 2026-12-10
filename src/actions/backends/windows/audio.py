"""Windows 11 / 10 audio output and media playback actions."""

from __future__ import annotations

import sys
from typing import TYPE_CHECKING, Callable, Optional, Sequence

from src.actions.backends.windows.win32_input import (
    VK_MEDIA_NEXT_TRACK,
    VK_MEDIA_PLAY_PAUSE,
    VK_MEDIA_PREV_TRACK,
    VK_VOLUME_DOWN,
    VK_VOLUME_MUTE,
    VK_VOLUME_UP,
    send_key_combo,
)
from src.actions.base import ActionStepSpec, AxisAction, BaseAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig

_WARNED: set[str] = set()


def _warn_once(key: str, message: str) -> None:
    if key in _WARNED:
        return
    _WARNED.add(key)
    print(f"Warning: {message}", file=sys.stderr)


def _with_core_audio_endpoint(
    fn: Callable[[object], None],
    *,
    capture: bool = False,
) -> bool:
    """Invokes `fn(endpoint_volume)` on the default Windows Core Audio endpoint via pycaw."""
    if sys.platform != "win32":
        return False

    try:
        from ctypes import POINTER, cast
        import comtypes
        from comtypes import CLSCTX_ALL
        from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    except Exception:
        _warn_once(
            "windows-pycaw-missing",
            "Windows Core Audio packages ('pycaw' / 'comtypes') not available; falling back where possible.",
        )
        return False

    com_initialized = False
    try:
        comtypes.CoInitialize()
        com_initialized = True

        if capture:
            if hasattr(AudioUtilities, "GetMicrophone"):
                device = AudioUtilities.GetMicrophone()
            else:
                enumerator = AudioUtilities.GetDeviceEnumerator()
                # eCapture = 1, eMultimedia = 1
                device = enumerator.GetDefaultAudioEndpoint(1, 1)
        else:
            device = AudioUtilities.GetSpeakers()

        if device is None:
            return False

        # Support both pycaw legacy Activate() and newer EndpointVolume property.
        endpoint = getattr(device, "EndpointVolume", None)
        if endpoint is None:
            interface = device.Activate(IAudioEndpointVolume._iid_, CLSCTX_ALL, None)
            endpoint = cast(interface, POINTER(IAudioEndpointVolume))

        fn(endpoint)
        return True
    except Exception:
        return False
    finally:
        if com_initialized:
            try:
                comtypes.CoUninitialize()
            except Exception:
                pass


def _adjust_output_volume(
    delta_percent: int,
    *,
    key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
) -> None:
    """Adjusts Windows output volume by `delta_percent` via pycaw, falling back to VK_VOLUME_*."""

    def _apply(endpoint: object) -> None:
        current = float(endpoint.GetMasterVolumeLevelScalar())  # type: ignore[attr-defined]
        target = min(1.0, max(0.0, current + (delta_percent / 100.0)))
        endpoint.SetMasterVolumeLevelScalar(target, None)  # type: ignore[attr-defined]

    if _with_core_audio_endpoint(_apply, capture=False):
        return

    # Fallback: Windows volume keys change volume in ~2% increments.
    sender = key_sender or send_key_combo
    vk = VK_VOLUME_UP if delta_percent >= 0 else VK_VOLUME_DOWN
    repeats = max(1, round(abs(delta_percent) / 2))
    for _ in range(repeats):
        sender((vk,))


def _toggle_output_mute(
    *,
    key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
) -> None:
    """Toggles Windows output mute via pycaw, falling back to VK_VOLUME_MUTE."""

    def _apply(endpoint: object) -> None:
        muted = bool(endpoint.GetMute())  # type: ignore[attr-defined]
        endpoint.SetMute(0 if muted else 1, None)  # type: ignore[attr-defined]

    if _with_core_audio_endpoint(_apply, capture=False):
        return

    sender = key_sender or send_key_combo
    sender((VK_VOLUME_MUTE,))


class _VolumeStepAction(BaseAction):
    """Single-direction Windows output volume step action."""

    def __init__(
        self,
        delta_percent: int,
        label: str,
        *,
        adjuster: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.delta_percent = delta_percent
        self.label = label
        self._adjuster = adjuster

    def execute(self) -> str:
        adjuster = self._adjuster or _adjust_output_volume
        adjuster(self.delta_percent)
        return self.label


class VolumeAction(AxisAction):
    """Adjusts Windows output volume via Core Audio (pycaw) with Win32 key fallback."""

    def __init__(
        self,
        step: int = 10,
        *,
        adjuster: Optional[Callable[[int], None]] = None,
    ) -> None:
        if step <= 0:
            raise ValueError(f"Volume step must be positive, got {step}")
        self.step = step
        self._adjuster = adjuster
        self.step_spec = ActionStepSpec(default=step, min_value=1, max_value=50, unit="%")
        self.positive: BaseAction = _VolumeStepAction(
            step,
            label="VOLUME +",
            adjuster=adjuster,
        )
        self.negative: BaseAction = _VolumeStepAction(
            -step,
            label="VOLUME -",
            adjuster=adjuster,
        )

    def with_step(self, step: int) -> VolumeAction:
        """Returns a VolumeAction configured with a per-binding step percentage."""
        return VolumeAction(step=step, adjuster=self._adjuster)


class VolumeMuteAction(BaseAction):
    """Toggles Windows output mute via Core Audio (pycaw) with VK_VOLUME_MUTE fallback."""

    def __init__(
        self,
        *,
        toggler: Optional[Callable[[], None]] = None,
    ) -> None:
        self.label = "VOLUME MUTE"
        self._toggler = toggler

    def execute(self) -> str:
        toggler = self._toggler or _toggle_output_mute
        toggler()
        return self.label


class _MediaKeyAction(BaseAction):
    """Dispatches a Windows media virtual key via native Win32 SendInput."""

    def __init__(
        self,
        vk_code: int,
        label: str,
        *,
        key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
    ) -> None:
        self.vk_code = vk_code
        self.label = label
        self._key_sender = key_sender

    def execute(self) -> str:
        sender = self._key_sender or send_key_combo
        sender((self.vk_code,))
        return self.label


class MediaPlayPauseAction(_MediaKeyAction):
    """Toggles media playback via Win32 VK_MEDIA_PLAY_PAUSE."""

    def __init__(
        self,
        *,
        key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
    ) -> None:
        super().__init__(VK_MEDIA_PLAY_PAUSE, label="PLAY / PAUSE", key_sender=key_sender)


class MediaNextPreviousAction(AxisAction):
    """Skips to the next or previous media track via Win32 media keys."""

    def __init__(
        self,
        *,
        key_sender: Optional[Callable[[Sequence[int]], bool]] = None,
    ) -> None:
        self.positive: BaseAction = _MediaKeyAction(
            VK_MEDIA_NEXT_TRACK,
            label="NEXT TRACK",
            key_sender=key_sender,
        )
        self.negative: BaseAction = _MediaKeyAction(
            VK_MEDIA_PREV_TRACK,
            label="PREV TRACK",
            key_sender=key_sender,
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Windows output audio and media playback actions."""
    volume = VolumeAction(step=action_cfg.volume_step)
    media_track = MediaNextPreviousAction()
    return {
        "volume": volume,
        "volume_up": volume.positive,
        "volume_down": volume.negative,
        "volume_mute": VolumeMuteAction(),
        "play_pause": MediaPlayPauseAction(),
        "media_track": media_track,
        "next_track": media_track.positive,
        "previous_track": media_track.negative,
    }
