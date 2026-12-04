"""Tests for src.actions (registry auto-detection, base contracts, and Omarchy backend)."""

from __future__ import annotations

import shutil
import subprocess
from types import SimpleNamespace

import pytest

from src.actions.backends.omarchy import OmarchyActionBackend
from src.actions.backends.omarchy.audio import VolumeAction
from src.actions.backends.omarchy.brightness import BrightnessAction
from src.actions.base import AxisAction, BaseAction, CallbackAction, CommandAction
from src.actions.registry import ActionBackendRegistry, create_actions
from src.config.schema import ActionConfig, CustomActionSpec


def test_action_backend_registry_auto_resolution_and_errors() -> None:
    reg = ActionBackendRegistry()
    assert reg.resolve_backend_name("auto", platform="linux") == "omarchy"
    assert reg.resolve_backend_name("auto", platform="win32") == "windows"
    assert reg.resolve_backend_name(" OMARCHY ") == "omarchy"

    with pytest.raises(ValueError, match="Unsupported platform"):
        reg.resolve_backend_name("auto", platform="darwin")

    with pytest.raises(ValueError):
        reg.get("auto", platform="win32")

    with pytest.raises(ValueError, match="Unknown action backend"):
        reg.get("nonexistent")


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


def test_omarchy_backend_create_actions_and_step_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(shutil, "which", lambda name: f"/usr/bin/{name}")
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
    # Force Linux platform so test also passes on Windows CI
    omarchy = reg.get("auto", platform="linux")
    assert isinstance(omarchy, OmarchyActionBackend)
    built = omarchy.build_actions(cfg)

    expected_commands: dict[str, tuple[str, tuple[str, ...]]] = {
        # audio.py
        "volume_up": ("omarchy-audio-output-volume", ("+12",)),
        "volume_down": ("omarchy-audio-output-volume", ("-12",)),
        "volume_mute": ("omarchy-audio-output-volume", ("mute-toggle",)),
        "play_pause": ("omarchy-shell", ("media", "playPause")),
        "next_track": ("omarchy-shell", ("media", "next")),
        "previous_track": ("omarchy-shell", ("media", "previous")),
        # brightness.py
        "brightness_up": ("omarchy-brightness-display", ("+15%",)),
        "brightness_down": ("omarchy-brightness-display", ("15%-",)),
        "nightlight_toggle": ("omarchy-toggle-nightlight", ()),
        # microphone.py
        "mic_mute": ("omarchy-audio-input-mute", ()),
        # windows.py
        "workspace_next": ("hyprctl", ("dispatch", 'hl.dsp.focus({ workspace = "m+1" })')),
        "workspace_prev": ("hyprctl", ("dispatch", 'hl.dsp.focus({ workspace = "m-1" })')),
        "window_next": (
            "hyprctl",
            ("--batch", "dispatch hl.dsp.window.cycle_next() ; dispatch hl.dsp.window.bring_to_top()"),
        ),
        "window_prev": (
            "hyprctl",
            (
                "--batch",
                'dispatch hl.dsp.window.alter_zorder({ mode = "bottom" }) ; dispatch hl.dsp.window.cycle_next({ next = false })',
            ),
        ),
        "tab_next": ("wtype", ("-M", "ctrl", "-k", "Tab", "-m", "ctrl")),
        "tab_prev": (
            "wtype",
            ("-M", "ctrl", "-M", "shift", "-k", "Tab", "-m", "shift", "-m", "ctrl"),
        ),
        "window_float": ("omarchy-hyprland-window-pop", ()),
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
    assert "window_fullscreen" not in built
    assert "window_close" not in built

    for action_name, (expected_bin, expected_args) in expected_commands.items():
        action = built[action_name]
        assert isinstance(action, CommandAction)
        assert action.binary_name == expected_bin
        assert action.args == expected_args

    for axis_name, (pos_name, neg_name) in axis_pairs.items():
        axis = built[axis_name]
        assert isinstance(axis, AxisAction)
        assert axis.positive is built[pos_name]
        assert axis.negative is built[neg_name]

    # On Linux, create_actions("auto") selects omarchy and injects custom commands
    monkeypatch.setattr("src.actions.registry.sys.platform", "linux")
    all_actions = create_actions(cfg)
    assert isinstance(all_actions["open_term"], CommandAction)
    assert all_actions["open_term"].args == ("-e", "zsh")
    assert all_actions["volume"].step == 12
    assert all_actions["volume"].with_step(5).positive.args == ("+5",)
    assert all_actions["volume"].with_step(5).negative.args == ("-5",)
    assert all_actions["brightness"].step == 15
    assert all_actions["brightness"].with_step(8).positive.args == ("+8%",)
    assert all_actions["brightness"].with_step(8).negative.args == ("8%-",)

    for bad_step in (0, -3):
        with pytest.raises(ValueError):
            VolumeAction(step=bad_step)
        with pytest.raises(ValueError):
            BrightnessAction(step=bad_step)
