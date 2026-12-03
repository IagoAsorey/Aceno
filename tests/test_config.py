"""Tests for src.config (schema, loader, and writer)."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.config.loader import load_config, parse_bindings
from src.config.schema import (
    DEFAULT_CONFIG_PATH,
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


def test_load_default_config() -> None:
    cfg = load_config(DEFAULT_CONFIG_PATH)
    assert cfg.camera.backend == "auto"
    assert cfg.actions.backend == "auto"
    assert cfg.detector.model_path.name == "hand_landmarker.task"
    assert "Right" in cfg.bindings
    assert "Left" in cfg.bindings
    assert "Any" in cfg.bindings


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
action = "next_profile"
""",
        encoding="utf-8",
    )

    cfg = load_config(custom_toml)
    assert cfg.camera.index == 2
    assert cfg.camera.backend == "v4l2"
    # Unspecified defaults inherited from config/default.toml
    assert cfg.camera.width == 640
    assert cfg.actions.backend == "auto"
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
            action="next_profile",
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
