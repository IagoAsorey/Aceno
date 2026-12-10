"""Tests for src.actions (registry auto-detection, base contracts, Linux & Windows backends)."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
from types import SimpleNamespace

import pytest

from src.actions.backends.linux import LinuxActionBackend
from src.actions.backends.linux.audio import (
    MediaControlAction,
    MediaNextPreviousAction,
    MediaPlayPauseAction,
    VolumeAction,
    VolumeMuteAction,
)
from src.actions.backends.linux.brightness import BrightnessAction
from src.actions.backends.linux.microphone import MicMuteAction
from src.actions.backends.linux.windows import (
    HyprlandDesktopProvider,
    UnsupportedDesktopProvider,
    detect_hyprland_dialect,
    resolve_desktop_provider,
)
from src.actions.backends.windows import WindowsActionBackend
from src.actions.backends.windows import audio as win_audio
from src.actions.backends.windows import brightness as win_brightness
from src.actions.backends.windows import microphone as win_mic
from src.actions.backends.windows import win32_input
from src.actions.backends.windows import windows as win_windows
from src.actions.base import AxisAction, BaseAction, CallbackAction, CommandAction
from src.actions.registry import ActionBackendRegistry, create_actions
from src.config.schema import ActionConfig, CustomActionSpec


def test_action_backend_registry_auto_resolution_and_errors() -> None:
    reg = ActionBackendRegistry()
    assert reg.resolve_backend_name("auto", platform="linux") == "linux"
    assert reg.resolve_backend_name("auto", platform="win32") == "windows"
    assert reg.resolve_backend_name(" LINUX ") == "linux"

    with pytest.raises(ValueError, match="Unsupported platform"):
        reg.resolve_backend_name("auto", platform="darwin")

    with pytest.raises(ValueError, match="Unknown action backend"):
        reg.get("nonexistent")

    with pytest.raises(ValueError, match="Unknown action backend"):
        reg.get("omarchy")


def test_command_action_cross_platform_popen_and_callback_action(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert not hasattr(BaseAction, "color")
    assert not hasattr(AxisAction, "execute_direction")

    popen_calls: list[tuple[list[str], dict[str, object]]] = []
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        subprocess,
        "Popen",
        lambda cmd, **kwargs: popen_calls.append((cmd, kwargs)),
    )

    monkeypatch.setattr("src.actions.base.sys.platform", "linux")
    cmd_action = CommandAction("echo", ["hello"], label="SAY HI")
    assert cmd_action.args == ("hello",)
    assert cmd_action.execute() == "SAY HI"
    assert popen_calls[-1][0] == ["/usr/bin/echo", "hello"]
    assert "creationflags" not in popen_calls[-1][1]

    monkeypatch.setattr("src.actions.base.sys.platform", "win32")
    monkeypatch.setattr(subprocess, "CREATE_NO_WINDOW", 0x08000000, raising=False)
    assert cmd_action.execute() == "SAY HI"
    assert popen_calls[-1][1]["creationflags"] == 0x08000000

    # OSError during Popen and missing binary are tolerated cleanly
    def fail_popen(*_a: object, **_kw: object) -> None:
        raise OSError("spawn failed")

    monkeypatch.setattr(subprocess, "Popen", fail_popen)
    assert cmd_action.execute() == "SAY HI"

    monkeypatch.setattr(shutil, "which", lambda _name: None)
    missing = CommandAction("missing_bin", [], label="MISSING")
    assert missing.binary_path is None
    assert missing.execute() == "MISSING"

    cb1 = CallbackAction(lambda: "DONE", label="FALLBACK")
    cb2 = CallbackAction(lambda: None, label="FALLBACK")
    assert cb1.execute() == "DONE"
    assert cb2.execute() == "FALLBACK"


def test_linux_backend_create_actions_default_providers_and_step_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(
        "src.actions.backends.linux.windows.detect_hyprland_dialect",
        lambda env=None: "classic",
    )
    cfg = ActionConfig(
        backend="auto",
        volume_step=12,
        brightness_step=15,
        custom={
            "open_term": CustomActionSpec(
                command=("alacritty", "-e", "zsh"),
                label="TERM",
            )
        },
    )

    reg = ActionBackendRegistry()
    linux_backend = reg.get("auto", platform="linux")
    assert isinstance(linux_backend, LinuxActionBackend)
    built = linux_backend.build_actions(cfg)

    expected_commands: dict[str, tuple[str, tuple[str, ...]]] = {
        # audio.py (wpctl + playerctl)
        "volume_up": ("wpctl", ("set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "12%+")),
        "volume_down": ("wpctl", ("set-volume", "@DEFAULT_AUDIO_SINK@", "12%-")),
        "volume_mute": ("wpctl", ("set-mute", "@DEFAULT_AUDIO_SINK@", "toggle")),
        "play_pause": ("playerctl", ("play-pause",)),
        "next_track": ("playerctl", ("next",)),
        "previous_track": ("playerctl", ("previous",)),
        # brightness.py (brightnessctl)
        "brightness_up": ("brightnessctl", ("set", "+15%")),
        "brightness_down": ("brightnessctl", ("set", "15%-")),
        # microphone.py (wpctl)
        "mic_mute": ("wpctl", ("set-mute", "@DEFAULT_AUDIO_SOURCE@", "toggle")),
        # windows.py (classic Hyprland + wtype)
        "workspace_next": ("hyprctl", ("dispatch", "workspace", "m+1")),
        "workspace_prev": ("hyprctl", ("dispatch", "workspace", "m-1")),
        "window_next": ("hyprctl", ("--batch", "dispatch cyclenext ; dispatch bringactivetotop")),
        "window_prev": (
            "hyprctl",
            ("--batch", "dispatch alterzorder bottom ; dispatch cyclenext prev"),
        ),
        "tab_next": ("wtype", ("-M", "ctrl", "-k", "Tab", "-m", "ctrl")),
        "tab_prev": (
            "wtype",
            ("-M", "ctrl", "-M", "shift", "-k", "Tab", "-m", "shift", "-m", "ctrl"),
        ),
    }

    axis_pairs = {
        "volume": ("volume_up", "volume_down"),
        "media_track": ("next_track", "previous_track"),
        "brightness": ("brightness_up", "brightness_down"),
        "workspace": ("workspace_next", "workspace_prev"),
        "window_switch": ("window_next", "window_prev"),
        "browser_tab": ("tab_next", "tab_prev"),
    }

    assert set(built.keys()) == set(expected_commands.keys()) | set(axis_pairs.keys())

    for action_name, (expected_bin, expected_args) in expected_commands.items():
        action = built[action_name]
        assert isinstance(action, BaseAction)
        assert action.binary_name == expected_bin
        assert action.args == expected_args

    for axis_name, (pos_name, neg_name) in axis_pairs.items():
        axis = built[axis_name]
        assert isinstance(axis, AxisAction)
        assert axis.positive is built[pos_name]
        assert axis.negative is built[neg_name]

    # On Linux, create_actions("auto") selects linux backend and injects custom commands
    monkeypatch.setattr("src.actions.registry.sys.platform", "linux")
    all_actions = create_actions(cfg)
    assert isinstance(all_actions["open_term"], CommandAction)
    assert all_actions["open_term"].args == ("-e", "zsh")
    assert all_actions["volume"].step == 12
    assert all_actions["volume"].with_step(5).positive.args == (
        "set-volume",
        "-l",
        "1.0",
        "@DEFAULT_AUDIO_SINK@",
        "5%+",
    )
    assert all_actions["volume"].with_step(5).negative.args == (
        "set-volume",
        "@DEFAULT_AUDIO_SINK@",
        "5%-",
    )
    assert all_actions["brightness"].step == 15
    assert all_actions["brightness"].with_step(8).positive.args == ("set", "+8%")
    assert all_actions["brightness"].with_step(8).negative.args == ("set", "8%-")

    for bad_step in (0, -3):
        with pytest.raises(ValueError):
            VolumeAction(step=bad_step)
        with pytest.raises(ValueError):
            BrightnessAction(step=bad_step)


def test_linux_audio_mic_brightness_provider_fallbacks_and_overrides(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Auto-fallback to pactl when wpctl is missing
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: f"/usr/bin/{name}" if name in {"pactl", "light"} else None,
    )
    vol = VolumeAction(step=7)
    assert vol.provider == "pactl"
    assert vol.positive.args == ("set-sink-volume", "@DEFAULT_SINK@", "+7%")
    assert vol.negative.args == ("set-sink-volume", "@DEFAULT_SINK@", "-7%")
    assert vol.with_step(3).provider == "pactl"
    assert vol.with_step(3).positive.args == ("set-sink-volume", "@DEFAULT_SINK@", "+3%")
    assert VolumeMuteAction().args == ("set-sink-mute", "@DEFAULT_SINK@", "toggle")
    assert MicMuteAction().args == ("set-source-mute", "@DEFAULT_SOURCE@", "toggle")

    bright = BrightnessAction(step=9)
    assert bright.provider == "light"
    assert bright.positive.args == ("-A", "9")
    assert bright.negative.args == ("-U", "9")
    assert bright.with_step(4).positive.args == ("-A", "4")

    # Explicit ALSA override
    vol_alsa = VolumeAction(step=5, provider="amixer")
    assert vol_alsa.provider == "amixer"
    assert vol_alsa.positive.args == ("set", "Master", "5%+")
    assert VolumeMuteAction(provider="amixer").args == ("set", "Master", "toggle")
    assert MicMuteAction(provider="amixer").args == ("set", "Capture", "toggle")

    # Logind busctl brightness fallback with sysfs calculation & clamping
    bl_dir = tmp_path / "backlight"
    dev = bl_dir / "amdgpu_bl1"
    dev.mkdir(parents=True)
    (dev / "brightness").write_text("50\n", encoding="utf-8")
    (dev / "max_brightness").write_text("100\n", encoding="utf-8")

    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/busctl" if name == "busctl" else None,
    )
    popen_cmds: list[list[str]] = []
    monkeypatch.setattr(
        subprocess,
        "Popen",
        lambda cmd, **_kw: popen_cmds.append(cmd),
    )

    logind_bright = BrightnessAction(step=20, provider="logind", sysfs_dir=bl_dir)
    assert logind_bright.provider == "busctl"
    assert logind_bright.positive.execute() == "BRIGHTNESS +"
    assert popen_cmds[-1] == [
        "/usr/bin/busctl",
        "call",
        "org.freedesktop.login1",
        "/org/freedesktop/login1/session/auto",
        "org.freedesktop.login1.Session",
        "SetBrightness",
        "ssu",
        "backlight",
        "amdgpu_bl1",
        "70",
    ]
    assert logind_bright.negative.execute() == "BRIGHTNESS -"
    assert popen_cmds[-1][-1] == "30"

    # Unknown provider raises ValueError
    with pytest.raises(ValueError, match="Unknown Linux audio provider"):
        VolumeAction(provider="nonexistent")
    with pytest.raises(ValueError, match="Unknown Linux brightness provider"):
        BrightnessAction(provider="nonexistent")


def test_linux_media_dbus_mpris_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.actions.backends.linux import audio as linux_audio

    monkeypatch.setattr(linux_audio, "_LAST_MPRIS_PLAYER", None)

    # No playerctl installed -> auto-selects gdbus MPRIS
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/gdbus" if name == "gdbus" else None,
    )
    run_calls: list[list[str]] = []
    player_states = {
        "org.mpris.MediaPlayer2.chromium.instance1": ("Stopped", False),
        "org.mpris.MediaPlayer2.vlc": ("Paused", True),
        "org.mpris.MediaPlayer2.spotify": ("Playing", True),
    }

    def fake_run(cmd: list[str], **_kwargs: object) -> SimpleNamespace:
        run_calls.append(cmd)
        joined = " ".join(cmd)
        if "ListNames" in joined:
            names = ", ".join(f"'{name}'" for name in player_states)
            return SimpleNamespace(returncode=0, stdout=f"([{names}],)")
        for name, (status, can_play) in player_states.items():
            if name in joined:
                if "PlaybackStatus" in joined:
                    return SimpleNamespace(returncode=0, stdout=f"(<'{status}'>,)")
                if "CanPlay" in joined:
                    val = "true" if can_play else "false"
                    return SimpleNamespace(returncode=0, stdout=f"(<{val}>,)")
                if "PlayPause" in joined:
                    next_status = "Paused" if status == "Playing" else "Playing"
                    player_states[name] = (next_status, can_play)
        return SimpleNamespace(returncode=0, stdout="()")

    monkeypatch.setattr(subprocess, "run", fake_run)

    play_pause = MediaPlayPauseAction(run_async=False)
    assert play_pause.provider == "gdbus"

    # 1st trigger: pauses Playing spotify (ignoring earlier Stopped chromium & Paused vlc)
    assert play_pause.execute() == "PLAY / PAUSE"
    assert run_calls[-1] == [
        "/usr/bin/gdbus",
        "call",
        "--session",
        "--dest",
        "org.mpris.MediaPlayer2.spotify",
        "--object-path",
        "/org/mpris/MediaPlayer2",
        "--method",
        "org.mpris.MediaPlayer2.Player.PlayPause",
    ]
    assert player_states["org.mpris.MediaPlayer2.spotify"][0] == "Paused"

    # 2nd trigger: remembers spotify and resumes it (instead of hitting chromium or vlc!)
    assert play_pause.execute() == "PLAY / PAUSE"
    assert run_calls[-1][4] == "org.mpris.MediaPlayer2.spotify"
    assert player_states["org.mpris.MediaPlayer2.spotify"][0] == "Playing"

    # Fresh start with no last player: prefers Paused player over Stopped player
    monkeypatch.setattr(linux_audio, "_LAST_MPRIS_PLAYER", None)
    player_states["org.mpris.MediaPlayer2.spotify"] = ("Paused", True)
    player_states["org.mpris.MediaPlayer2.vlc"] = ("Stopped", False)
    assert play_pause.execute() == "PLAY / PAUSE"
    assert run_calls[-1][4] == "org.mpris.MediaPlayer2.spotify"

    # All Stopped: prefers player with CanPlay=true over CanPlay=false
    monkeypatch.setattr(linux_audio, "_LAST_MPRIS_PLAYER", None)
    player_states["org.mpris.MediaPlayer2.spotify"] = ("Stopped", True)
    assert play_pause.execute() == "PLAY / PAUSE"
    assert run_calls[-1][4] == "org.mpris.MediaPlayer2.spotify"

    # Explicit dbus-send provider
    monkeypatch.setattr(
        shutil,
        "which",
        lambda name: "/usr/bin/dbus-send" if name == "dbus-send" else None,
    )
    run_calls.clear()
    player_states["org.mpris.MediaPlayer2.spotify"] = ("Playing", True)
    media_axis = MediaNextPreviousAction(provider="dbus", run_async=False)
    assert media_axis.provider == "dbus-send"
    assert media_axis.positive.execute() == "NEXT TRACK"
    assert run_calls[-1] == [
        "/usr/bin/dbus-send",
        "--session",
        "--type=method_call",
        "--dest=org.mpris.MediaPlayer2.spotify",
        "/org/mpris/MediaPlayer2",
        "org.mpris.MediaPlayer2.Player.Next",
    ]

    with pytest.raises(ValueError, match="Unsupported MPRIS method"):
        MediaControlAction("InvalidMethod", label="BAD")


def test_linux_desktop_provider_hyprland_dialects_and_unsupported_fallback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")

    # Dialect detection: lua file present -> lua, absent -> classic
    lua_file = tmp_path / "hyprland.lua"
    assert detect_hyprland_dialect(lua_config_paths=(lua_file,)) == "classic"
    lua_file.write_text("-- lua config\n", encoding="utf-8")
    assert detect_hyprland_dialect(lua_config_paths=(lua_file,)) == "lua"

    # Explicit hyprland-lua provider
    lua_provider = resolve_desktop_provider("hyprland-lua")
    assert isinstance(lua_provider, HyprlandDesktopProvider)
    assert lua_provider.dialect == "lua"
    assert lua_provider.build_workspace_action().positive.args == (
        "dispatch",
        'hl.dsp.focus({ workspace = "m+1" })',
    )
    assert lua_provider.build_window_switch_action().negative.args == (
        "--batch",
        'dispatch hl.dsp.window.alter_zorder({ mode = "bottom" }) ; dispatch hl.dsp.window.cycle_next({ next = false })',
    )

    # Unsupported DE degrades gracefully to no-ops
    unsupported = resolve_desktop_provider(
        "auto",
        env={"XDG_CURRENT_DESKTOP": "GNOME"},
        which=lambda _name: None,
    )
    assert isinstance(unsupported, UnsupportedDesktopProvider)
    assert unsupported.build_workspace_action().positive.execute() == "WORKSPACE +"
    assert unsupported.build_window_switch_action().negative.execute() == "PREV WINDOW"
    assert unsupported.build_browser_tab_action().positive.execute() == "NEXT TAB"

    with pytest.raises(ValueError, match="Unknown Linux desktop provider"):
        resolve_desktop_provider("unknown_wm")


def test_windows_backend_parity_and_actions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    cfg = ActionConfig(backend="auto", volume_step=12, brightness_step=15)
    reg = ActionBackendRegistry()
    win_backend = reg.get("auto", platform="win32")
    assert isinstance(win_backend, WindowsActionBackend)

    built = win_backend.build_actions(cfg)
    expected_actions = {
        "volume",
        "volume_up",
        "volume_down",
        "volume_mute",
        "play_pause",
        "media_track",
        "next_track",
        "previous_track",
        "brightness",
        "brightness_up",
        "brightness_down",
        "mic_mute",
        "workspace",
        "workspace_next",
        "workspace_prev",
        "window_switch",
        "window_next",
        "window_prev",
        "browser_tab",
        "tab_next",
        "tab_prev",
    }
    assert set(built.keys()) == expected_actions

    # Verify Win32 SendInput combos for media, workspaces, windows, and tabs
    sent_combos: list[tuple[int, ...]] = []
    fake_sender = lambda codes: (sent_combos.append(tuple(codes)) or True)
    monkeypatch.setattr(win_audio, "send_key_combo", fake_sender)
    monkeypatch.setattr(win_windows, "send_key_combo", fake_sender)

    assert built["play_pause"].execute() == "PLAY / PAUSE"
    assert built["next_track"].execute() == "NEXT TRACK"
    assert built["previous_track"].execute() == "PREV TRACK"
    assert built["workspace_next"].execute() == "WORKSPACE +"
    assert built["workspace_prev"].execute() == "WORKSPACE -"
    assert built["window_next"].execute() == "NEXT WINDOW"
    assert built["window_prev"].execute() == "PREV WINDOW"
    assert built["tab_next"].execute() == "NEXT TAB"
    assert built["tab_prev"].execute() == "PREV TAB"

    assert sent_combos == [
        (win32_input.VK_MEDIA_PLAY_PAUSE,),
        (win32_input.VK_MEDIA_NEXT_TRACK,),
        (win32_input.VK_MEDIA_PREV_TRACK,),
        (win32_input.VK_LWIN, win32_input.VK_CONTROL, win32_input.VK_RIGHT),
        (win32_input.VK_LWIN, win32_input.VK_CONTROL, win32_input.VK_LEFT),
        (win32_input.VK_MENU, win32_input.VK_ESCAPE),
        (win32_input.VK_MENU, win32_input.VK_SHIFT, win32_input.VK_ESCAPE),
        (win32_input.VK_CONTROL, win32_input.VK_TAB),
        (win32_input.VK_CONTROL, win32_input.VK_SHIFT, win32_input.VK_TAB),
    ]

    # Volume fallback to VK_VOLUME_UP/DOWN when Core Audio is unavailable
    sent_combos.clear()
    monkeypatch.setattr(win_audio, "_with_core_audio_endpoint", lambda _fn, capture=False: False)
    assert built["volume_up"].execute() == "VOLUME +"
    assert sent_combos == [(win32_input.VK_VOLUME_UP,)] * 6  # 12% / 2%
    sent_combos.clear()
    assert built["volume_mute"].execute() == "VOLUME MUTE"
    assert sent_combos == [(win32_input.VK_VOLUME_MUTE,)]

    # Volume & Mic mute with mocked Core Audio endpoint
    class _FakeEndpoint:
        def __init__(self) -> None:
            self.level = 0.5
            self.muted = 0

        def GetMasterVolumeLevelScalar(self) -> float:
            return self.level

        def SetMasterVolumeLevelScalar(self, val: float, _ctx: object) -> None:
            self.level = val

        def GetMute(self) -> int:
            return self.muted

        def SetMute(self, val: int, _ctx: object) -> None:
            self.muted = val

    out_ep = _FakeEndpoint()
    mic_ep = _FakeEndpoint()

    def fake_core_audio(fn: object, *, capture: bool = False) -> bool:
        fn(mic_ep if capture else out_ep)  # type: ignore[operator]
        return True

    monkeypatch.setattr(win_audio, "_with_core_audio_endpoint", fake_core_audio)
    monkeypatch.setattr(win_mic, "_with_core_audio_endpoint", fake_core_audio)

    assert built["volume_up"].execute() == "VOLUME +"
    assert out_ep.level == pytest.approx(0.62)
    assert built["volume"].with_step(50).positive.execute() == "VOLUME +"
    assert out_ep.level == pytest.approx(1.0)
    assert built["volume_mute"].execute() == "VOLUME MUTE"
    assert out_ep.muted == 1
    assert built["mic_mute"].execute() == "MIC MUTE"
    assert mic_ep.muted == 1

    # Brightness action step & validation
    deltas: list[int] = []
    bright = win_brightness.BrightnessAction(
        step=15,
        adjuster=deltas.append,
        run_async=False,
    )
    assert bright.positive.execute() == "BRIGHTNESS +"
    assert bright.negative.execute() == "BRIGHTNESS -"
    assert bright.with_step(7).positive.execute() == "BRIGHTNESS +"
    assert deltas == [15, -15, 7]

    for bad_step in (0, -5):
        with pytest.raises(ValueError):
            win_audio.VolumeAction(step=bad_step)
        with pytest.raises(ValueError):
            win_brightness.BrightnessAction(step=bad_step)

    # send_key_combo safely returns False on non-win32 platforms
    monkeypatch.setattr(win32_input.sys, "platform", "linux")
    assert win32_input.send_key_combo((win32_input.VK_TAB,)) is False

    # Verify Web UI catalog categorizes Windows actions cleanly
    from src.ui.web.catalog import _action_category

    assert _action_category("volume", built["volume"], None, set()) == "audio"
    assert _action_category("volume_up", built["volume_up"], built["volume"], set()) == "audio"
    assert _action_category("brightness", built["brightness"], None, set()) == "brightness"
    assert _action_category("mic_mute", built["mic_mute"], None, set()) == "microphone"
    assert _action_category("workspace", built["workspace"], None, set()) == "windows"
    assert _action_category("workspace_next", built["workspace_next"], built["workspace"], set()) == "windows"
