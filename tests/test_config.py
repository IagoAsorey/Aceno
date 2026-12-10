"""Tests for src.config (schema, loader, and writer)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.config.defaults import build_default_config, ensure_config_file
from src.config.loader import load_config, parse_bindings
from src.config.schema import (
    ActionConfig,
    BindingRule,
    CameraConfig,
    CustomActionSpec,
    ProcessingConfig,
    UIConfig,
)
from src.config.writer import (
    fingers_to_mask,
    normalize_fingers,
    ordered_hands,
    replace_bindings_section,
    save_bindings,
)


def test_schema_defaults_reflect_cleanup() -> None:
    cam = CameraConfig()
    ui = UIConfig()
    proc = ProcessingConfig()
    act = ActionConfig()
    spec = CustomActionSpec(command=("echo", "ok"))

    assert cam.backend == "auto"
    assert act.backend == "auto"
    assert not hasattr(ui, "window_name")
    assert not hasattr(proc, "ema_alpha")
    assert not hasattr(spec, "color")


def test_load_default_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    preset_cfg = build_default_config()
    assert preset_cfg.camera.backend == "auto"
    assert preset_cfg.actions.backend == "auto"
    assert preset_cfg.detector.model_path.name == "hand_landmarker.task"
    assert preset_cfg.bindings["Right"] == [
        BindingRule(gesture="pinch", action="play_pause", fingers=("thumb", "index")),
        BindingRule(
            gesture="pinch", action="volume_mute", fingers=("thumb", "index", "middle")
        ),
        BindingRule(
            gesture="pinch_wheel",
            action="volume",
            fingers=("thumb", "index"),
            threshold=0.12,
        ),
        BindingRule(
            gesture="pinch_swipe_horizontal",
            action="media_track",
            fingers=("thumb", "index"),
            threshold=0.05,
        ),
    ]
    assert preset_cfg.bindings["Left"] == [
        BindingRule(
            gesture="pose_swipe_horizontal",
            action="workspace",
            fingers=("index", "middle"),
            threshold=0.08,
        ),
        BindingRule(
            gesture="pose_swipe_horizontal",
            action="browser_tab",
            fingers=("index", "middle", "ring"),
            threshold=0.05,
        ),
        BindingRule(
            gesture="pose_swipe_horizontal",
            action="window_switch",
            fingers=("thumb", "index", "middle"),
            threshold=0.05,
        ),
    ]

    # Missing default config auto-generates config/local.toml without overwriting user edits.
    local_cfg_path = tmp_path / "config" / "local.toml"
    monkeypatch.setattr("src.config.loader.DEFAULT_CONFIG_PATH", local_cfg_path)
    monkeypatch.setattr("src.config.defaults.DEFAULT_CONFIG_PATH", local_cfg_path)

    loaded = load_config()
    assert local_cfg_path.is_file()
    assert loaded == preset_cfg

    custom_text = '[camera]\nindex = 3\n[[bindings.Any]]\ngesture = "pinch"\nfingers = [1, 1, 0, 0, 0]\naction = "play_pause"\n'
    local_cfg_path.write_text(custom_text, encoding="utf-8")
    ensure_config_file()
    assert local_cfg_path.read_text(encoding="utf-8") == custom_text
    assert load_config().camera.index == 3


def test_load_custom_toml_inherits_defaults_and_parses_custom_and_profiles(
    tmp_path: Path,
) -> None:
    custom_toml = tmp_path / "custom.toml"
    custom_toml.write_text(
        """
[camera]
index = 2
backend = " V4L2 "

[actions]
backend = " AUTO "

[actions.providers]
audio = " PACTL "
desktop = " hyprland-classic "

[actions.custom.open_term]
command = ["alacritty", "-e", "bash"]
label = "TERMINAL"

[[bindings.Right]]
gesture = "pinch_wheel"
fingers = [1, 1, 0, 0, 0]
action = "volume"
invert = true
threshold = 0.22
step = 15

[[profiles.presentation.Left]]
gesture = "pose"
fingers = [0, 1, 0, 0, 0]
action = "mic_mute"
""",
        encoding="utf-8",
    )

    cfg = load_config(custom_toml)
    assert cfg.camera.index == 2
    assert cfg.camera.backend == "v4l2"
    # Unspecified defaults inherited from schema dataclasses
    assert cfg.camera.width == 640
    assert cfg.actions.backend == "auto"
    assert cfg.actions.providers == {"audio": "pactl", "desktop": "hyprland-classic"}
    assert cfg.actions.custom["open_term"] == CustomActionSpec(
        command=("alacritty", "-e", "bash"),
        label="TERMINAL",
    )
    assert cfg.bindings["Right"] == [
        BindingRule(
            gesture="pinch_wheel",
            action="volume",
            fingers=("thumb", "index"),
            invert=True,
            threshold=0.22,
            step=15,
        )
    ]
    assert cfg.profiles["presentation"]["Left"] == [
        BindingRule(
            gesture="pose",
            action="mic_mute",
            fingers=("index",),
        )
    ]


def test_load_config_validation_errors(tmp_path: Path) -> None:
    missing = tmp_path / "does_not_exist.toml"
    with pytest.raises(FileNotFoundError):
        load_config(missing)

    bad_configs = [
        '[camera]\nbackend = "invalid_backend"\n',
        "[camera]\nwidth = 0\n",
        "[actions]\nvolume_step = -1\n",
        '[actions]\nbackend = ""\n',
        '[actions.providers]\naudio = ""\n',
        '[actions.custom.bad]\ncommand = []\n',
        '[[bindings.Right]]\ngesture = "pinch"\nfingers = [1, 2, 0, 0, 0]\naction = "play_pause"\n',
        '[[bindings.Right]]\ngesture = "pinch"\nstep = 0\naction = "play_pause"\n',
        '[[bindings.Right]]\ngesture = "pinch"\nthreshold = -0.1\naction = "play_pause"\n',
        '[[bindings.Right]]\ngesture = ""\naction = "play_pause"\n',
    ]
    for idx, content in enumerate(bad_configs):
        p = tmp_path / f"bad_{idx}.toml"
        p.write_text(content, encoding="utf-8")
        with pytest.raises(ValueError):
            load_config(p)


def test_normalize_fingers_and_masks() -> None:
    assert normalize_fingers([1, 1, 0, 0, 0]) == ("thumb", "index")
    assert normalize_fingers(("pinky", "thumb")) == ("thumb", "pinky")
    assert normalize_fingers([" Index ", "Ring"]) == ("index", "ring")
    assert fingers_to_mask(("thumb", "middle", "pinky")) == [1, 0, 1, 0, 1]

    with pytest.raises(ValueError):
        normalize_fingers([1, 1, 0])  # wrong length
    with pytest.raises(ValueError):
        normalize_fingers([1, 2, 0, 0, 0])  # non-binary element
    with pytest.raises(ValueError):
        normalize_fingers([0, -1, 0, 0, 0])
    with pytest.raises(ValueError):
        normalize_fingers(["unknown_finger"])


def test_parse_bindings_public_api_and_ordered_hands() -> None:
    parsed = parse_bindings(
        {
            "Left": [
                {
                    "gesture": "pose",
                    "fingers": [0, 1, 0, 0, 0],
                    "action": "play_pause",
                }
            ]
        }
    )
    assert parsed["Left"][0].fingers == ("index",)
    assert ordered_hands({"Any": [parsed["Left"][0]], "Right": [parsed["Left"][0]], "Custom": [parsed["Left"][0]]}) == [
        "Right",
        "Any",
        "Custom",
    ]


def test_save_bindings_preserves_comments_and_trailing_sections(tmp_path: Path) -> None:
    toml_path = tmp_path / "aceno.toml"
    toml_path.write_text(
        """[camera]
index = 0

# Header comment before bindings
[[bindings.Right]]
gesture = "pinch"
fingers = [1, 1, 0, 0, 0]
action = "play_pause"

[profiles.work]
[[profiles.work.Left]]
gesture = "pose"
fingers = [0, 1, 0, 0, 0]
action = "mic_mute"
""",
        encoding="utf-8",
    )

    new_bindings = {
        "Left": [
            BindingRule(
                gesture="pose_swipe_horizontal",
                action="volume",
                fingers=("index", "middle"),
                invert=True,
                threshold=0.06,
                step=12,
            )
        ],
        "Right": [
            BindingRule(gesture="pinch", action="volume_mute", fingers=("thumb", "index"))
        ],
    }

    save_bindings(new_bindings, toml_path)
    saved_text = toml_path.read_text(encoding="utf-8")

    assert "# Header comment before bindings" in saved_text
    assert "[profiles.work]" in saved_text
    assert 'action = "mic_mute"' in saved_text
    assert saved_text.index("[[bindings.Right]]") < saved_text.index("[[bindings.Left]]")

    reloaded = load_config(toml_path)
    assert reloaded.bindings["Right"] == new_bindings["Right"]
    assert reloaded.bindings["Left"] == new_bindings["Left"]

    # Also verify empty bindings cleanly removes section while keeping surrounding content
    empty_replaced = replace_bindings_section(saved_text, {})
    assert "[[bindings." not in empty_replaced
    assert "[profiles.work]" in empty_replaced


def test_portable_paths_linux_windows_and_frozen_mode(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from src.config import paths

    fake_home = tmp_path / "home"
    fake_home.mkdir()

    # Linux & Windows standard user config/cache directories
    assert (
        paths.get_user_config_dir(platform="linux", env={}, home=fake_home)
        == fake_home / ".config" / "aceno"
    )
    assert (
        paths.get_user_config_dir(
            platform="linux",
            env={"XDG_CONFIG_HOME": str(tmp_path / "xdg_cfg")},
            home=fake_home,
        )
        == tmp_path / "xdg_cfg" / "aceno"
    )
    assert (
        paths.get_user_cache_dir(
            platform="linux",
            env={"XDG_CACHE_HOME": str(tmp_path / "xdg_cache")},
            home=fake_home,
        )
        == tmp_path / "xdg_cache" / "aceno"
    )
    assert (
        paths.get_user_config_dir(
            platform="win32",
            env={"APPDATA": str(tmp_path / "Roaming")},
            home=fake_home,
        )
        == tmp_path / "Roaming" / "Aceno"
    )
    assert (
        paths.get_user_cache_dir(
            platform="win32",
            env={"LOCALAPPDATA": str(tmp_path / "Local")},
            home=fake_home,
        )
        == tmp_path / "Local" / "Aceno"
    )

    # Source checkout (not frozen): writable repo keeps local config & models dirs
    repo_root = tmp_path / "repo"
    repo_root.mkdir()
    monkeypatch.setattr(paths.sys, "frozen", False, raising=False)
    assert (
        paths.get_default_config_path(
            platform="linux", env={}, home=fake_home, project_root=repo_root
        )
        == repo_root / "config" / "local.toml"
    )
    assert (
        paths.get_default_model_path(
            platform="linux", env={}, home=fake_home, project_root=repo_root
        )
        == repo_root / "models" / "hand_landmarker.task"
    )

    # Frozen packaged build: config -> user config dir, bundled model & static assets -> _MEIPASS
    bundle_dir = tmp_path / "bundle"
    bundled_model = bundle_dir / "models" / "hand_landmarker.task"
    bundled_model.parent.mkdir(parents=True)
    bundled_model.write_bytes(b"bundled-task-bytes")
    bundled_static = bundle_dir / "src" / "ui" / "web" / "static"
    bundled_static.mkdir(parents=True)

    monkeypatch.setattr(paths.sys, "frozen", True, raising=False)
    monkeypatch.setattr(paths.sys, "_MEIPASS", str(bundle_dir), raising=False)

    assert (
        paths.get_default_config_path(
            platform="linux", env={}, home=fake_home, project_root=repo_root
        )
        == fake_home / ".config" / "aceno" / "local.toml"
    )
    assert (
        paths.get_default_model_path(
            platform="linux", env={}, home=fake_home, project_root=repo_root
        )
        == bundled_model
    )
    assert (
        paths.resolve_configured_model_path(
            "models/hand_landmarker.task",
            platform="linux",
            env={},
            home=fake_home,
            project_root=repo_root,
        )
        == bundled_model
    )
    explicit_abs = tmp_path / "custom.task"
    assert paths.resolve_configured_model_path(explicit_abs) == explicit_abs
    assert paths.get_web_static_dir(project_root=repo_root) == bundled_static

    # Frozen build without bundled model falls back to user cache dir
    bundled_model.unlink()
    assert (
        paths.get_default_model_path(
            platform="linux", env={}, home=fake_home, project_root=repo_root
        )
        == fake_home / ".cache" / "aceno" / "models" / "hand_landmarker.task"
    )
