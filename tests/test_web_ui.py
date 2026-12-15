"""Tests for src.ui (catalog, stream, web HTTP endpoints, opencv_hud) and main.py CLI."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
import select
import socket
import sys
import threading
from types import SimpleNamespace
from typing import Any
import urllib.error
import urllib.request

import pytest

import main as cli_main
from src.config.defaults import build_default_config, render_default_config_toml
from src.config.loader import load_config
from src.config.schema import ActionConfig, AppConfig, CustomActionSpec
from src.core.types import ActionFeedback, FINGER_NAMES, FrameSnapshot, HandData, Landmark
from src.ui.web.catalog import (
    _action_category,
    build_catalog,
    serialize_bindings,
    validate_and_parse_bindings_payload,
)
from src.ui.web.server import _ConfigUIHandler, create_web_server
from src.ui.web.stream import VideoStreamHub, WebStreamVisualizer
from tests.conftest import FakeImage


def test_web_catalog_and_validation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("src.actions.registry.sys.platform", "linux")
    cfg = build_default_config()
    catalog = build_catalog(cfg)

    assert [item["id"] for item in catalog["fingers"]] == list(FINGER_NAMES)
    assert [item["label"] for item in catalog["fingers"]] == [
        "Thumb",
        "Index",
        "Middle",
        "Ring",
        "Pinky",
    ]

    serialized = serialize_bindings(cfg.bindings, catalog)
    parsed, errors = validate_and_parse_bindings_payload(serialized, catalog)
    assert not errors
    assert len(parsed) == len(cfg.bindings)

    bad_payloads: list[Any] = [
        "not-a-list",
        [{"hand": "Foot", "gesture": "pinch", "action": "play_pause", "fingers": [1, 1, 0, 0, 0]}],
        [{"hand": "Right", "gesture": "nope", "action": "play_pause", "fingers": [1, 1, 0, 0, 0]}],
        [{"hand": "Right", "gesture": "pinch", "action": "nope", "fingers": [1, 1, 0, 0, 0]}],
        [{"hand": "Right", "gesture": "pinch", "action": "volume", "fingers": [1, 1, 0, 0, 0]}],
        [{"hand": "Right", "gesture": "pinch", "action": "play_pause", "fingers": [0, 0, 0, 0, 0]}],
        [{"hand": "Right", "gesture": "pinch", "action": "play_pause", "fingers": [0, 1, 1, 0, 0]}],
        [{"hand": "Right", "gesture": "pinch_wheel", "action": "volume", "fingers": [1, 1, 0, 0, 0], "threshold": 99.0}],
        [{"hand": "Right", "gesture": "pinch_wheel", "action": "volume", "fingers": [1, 1, 0, 0, 0], "step": 999}],
    ]
    for bad in bad_payloads:
        _, errs = validate_and_parse_bindings_payload(bad, catalog)
        assert errs

    # Duplicate key rejected
    dup_item = {"hand": "Right", "gesture": "pinch", "action": "play_pause", "fingers": [1, 1, 0, 0, 0]}
    _, dup_errs = validate_and_parse_bindings_payload([dup_item, dup_item], catalog)
    assert any("duplicate binding" in err for err in dup_errs)


def test_web_catalog_grouping_ordering_and_clean_labels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr("src.actions.registry.sys.platform", "linux")
    cfg = AppConfig(
        actions=ActionConfig(
            custom={
                "lock_screen": CustomActionSpec(
                    command=("loginctl", "lock-session"),
                    label="Lock Screen",
                ),
                "open_terminal": CustomActionSpec(
                    command=("xdg-terminal-exec",),
                    label="",
                ),
            }
        )
    )
    catalog = build_catalog(cfg)
    actions = catalog["actions"]

    # Categories must be grouped cleanly in module order, finishing with custom.
    seen_categories: list[str] = []
    for act in actions:
        if not seen_categories or seen_categories[-1] != act["category"]:
            seen_categories.append(act["category"])
    assert seen_categories == ["audio", "brightness", "microphone", "windows", "custom"]

    # Within each category, standalone singles appear first, then each axis action sits
    # immediately below its positive/negative single aliases.
    names_by_category = {
        cat: [act["name"] for act in actions if act["category"] == cat]
        for cat in seen_categories
    }
    assert names_by_category["audio"] == [
        "volume_mute",
        "play_pause",
        "volume_up",
        "volume_down",
        "volume",
        "next_track",
        "previous_track",
        "media_track",
    ]
    assert names_by_category["brightness"] == [
        "brightness_up",
        "brightness_down",
        "brightness",
    ]
    assert names_by_category["microphone"] == ["mic_mute"]
    assert names_by_category["windows"] == [
        "workspace_next",
        "workspace_prev",
        "workspace",
        "window_next",
        "window_prev",
        "window_switch",
        "tab_next",
        "tab_prev",
        "browser_tab",
    ]
    assert names_by_category["custom"] == ["lock_screen", "open_terminal"]

    # Single clean action labels (no double-text formatting or raw identifiers).
    labels_by_name = {act["name"]: act["label"] for act in actions}
    assert labels_by_name["volume"] == "Volume (Up / Down)"
    assert labels_by_name["volume_mute"] == "Mute Volume"
    assert labels_by_name["workspace"] == "Workspace (Next / Prev)"
    assert labels_by_name["window_switch"] == "Switch Window (Next / Prev)"
    assert labels_by_name["browser_tab"] == "Browser Tab (Next / Prev)"
    assert labels_by_name["lock_screen"] == "Lock Screen"
    assert labels_by_name["open_terminal"] == "Open Terminal"
    for act in actions:
        assert "group" not in act
        assert " — " not in act["label"]
        assert "_" not in act["label"]

    actions_by_name = {act["name"]: act for act in actions}
    assert actions_by_name["volume"]["positive_label"] == "Volume Up"
    assert actions_by_name["volume"]["negative_label"] == "Volume Down"
    assert actions_by_name["workspace"]["positive_label"] == "Next Workspace"
    assert actions_by_name["workspace"]["negative_label"] == "Previous Workspace"

    # Flat OS backend modules (e.g. backends.windows) must not match the 'windows' category.
    FlatWinAction = type("FlatWinAction", (), {"__module__": "src.actions.backends.windows"})
    PkgWinAction = type("PkgWinAction", (), {"__module__": "src.actions.backends.linux.windows"})
    WinAudioAction = type("WinAudioAction", (), {"__module__": "src.actions.backends.windows.audio"})
    assert _action_category("vol", FlatWinAction(), None, set()) == "other"
    assert _action_category("ws", PkgWinAction(), None, set()) == "windows"
    assert _action_category("vol", WinAudioAction(), None, set()) == "audio"

    # Gesture order: Pinch -> Pinch Swipe -> Pinch Wheel -> Pose -> Pose Swipe.
    single_gestures = [g for g in catalog["gestures"] if g["kind"] == "single"]
    axis_gestures = [g for g in catalog["gestures"] if g["kind"] == "axis"]

    assert [g["name"] for g in single_gestures] == [
        "pinch",
        "pinch_swipe_right",
        "pinch_swipe_left",
        "pinch_swipe_up",
        "pinch_swipe_down",
        "pinch_wheel_right",
        "pinch_wheel_left",
        "pose",
        "pose_swipe_right",
        "pose_swipe_left",
        "pose_swipe_up",
        "pose_swipe_down",
    ]
    assert [g["name"] for g in axis_gestures] == [
        "pinch_swipe_horizontal",
        "pinch_swipe_vertical",
        "pinch_wheel",
        "pose_swipe_horizontal",
        "pose_swipe_vertical",
    ]
    gesture_labels = {g["name"]: g["label"] for g in catalog["gestures"]}
    assert gesture_labels["pinch"] == "Pinch"
    assert gesture_labels["pinch_wheel"] == "Pinch Wheel"
    assert gesture_labels["pose"] == "Pose Hold"
    assert gesture_labels["pose_swipe_horizontal"] == "Pose Swipe (Horizontal)"
    assert all(
        g["family_label"] == ("Pinch" if g["family"] == "pinch" else "Pose")
        for g in catalog["gestures"]
    )


def test_video_stream_hub_and_web_stream_visualizer(
    fake_cv2_numpy: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    hub = VideoStreamHub()
    vis = WebStreamVisualizer(hub, jpeg_quality=85)
    monkeypatch.delitem(sys.modules, "src.ui.opencv_hud", raising=False)

    lms = tuple(Landmark(0.5, 0.5, 0.0) for _ in range(21))
    snapshot = FrameSnapshot(
        frame_bgr=FakeImage(),
        hands=(HandData(label="Right", landmarks=lms),),
    )

    # Zero connected viewers -> skips OpenCV encoding completely
    assert vis.render(snapshot) is False
    assert fake_cv2_numpy.imencode_calls == []

    received: list[bytes] = []

    def consume() -> None:
        for frame in hub.iter_frames(wait_timeout_sec=0.05):
            received.append(frame)
            if len(received) >= 1:
                hub.close()
                break

    consumer = threading.Thread(target=consume, daemon=True)
    consumer.start()
    # Wait briefly until consumer increments _client_count
    for _ in range(100):
        if hub.has_clients:
            break
        threading.Event().wait(0.005)
    assert hub.has_clients is True

    vis.render(snapshot)
    consumer.join(timeout=2.0)
    assert hub.get_status() == ("active", "")

    vis.set_camera_status("waiting", "Camera is busy")
    assert hub.get_status() == ("waiting", "Camera is busy")
    assert hub._latest_jpeg is None

    vis.close()
    assert received == [b"fake-jpeg-bytes"]
    assert len(fake_cv2_numpy.imencode_calls) == 1


def test_is_client_disconnected_linux_and_windows_fallback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeSocket:
        def __init__(self, recv_result: bytes = b"", raise_exc: Exception | None = None, prev_timeout: float | None = 2.0) -> None:
            self.recv_result = recv_result
            self.raise_exc = raise_exc
            self.timeout = prev_timeout
            self.blocking_calls: list[bool] = []
            self.timeout_restores: list[float | None] = []

        def gettimeout(self) -> float | None:
            return self.timeout

        def setblocking(self, flag: bool) -> None:
            self.blocking_calls.append(flag)
            self.timeout = None if flag else 0.0

        def settimeout(self, val: float | None) -> None:
            self.timeout_restores.append(val)
            self.timeout = val

        def recv(self, _n: int, _flags: int) -> bytes:
            if self.raise_exc is not None:
                raise self.raise_exc
            return self.recv_result

    handler = _ConfigUIHandler.__new__(_ConfigUIHandler)
    monkeypatch.setattr(select, "select", lambda r, _w, _e, _t: (r, [], []))

    # Linux path with MSG_DONTWAIT
    monkeypatch.setattr(socket, "MSG_DONTWAIT", 0x40, raising=False)
    handler.connection = FakeSocket(recv_result=b"")
    assert handler._is_client_disconnected() is True
    handler.connection = FakeSocket(recv_result=b"x")
    assert handler._is_client_disconnected() is False
    handler.connection = FakeSocket(raise_exc=BlockingIOError())
    assert handler._is_client_disconnected() is False
    handler.connection = FakeSocket(raise_exc=OSError("reset"))
    assert handler._is_client_disconnected() is True

    # Windows path without MSG_DONTWAIT
    monkeypatch.delattr(socket, "MSG_DONTWAIT", raising=False)
    win_sock = FakeSocket(recv_result=b"", prev_timeout=5.0)
    handler.connection = win_sock
    assert handler._is_client_disconnected() is True
    assert win_sock.blocking_calls == [False]
    assert win_sock.timeout_restores == [5.0]

    win_busy = FakeSocket(raise_exc=BlockingIOError(), prev_timeout=None)
    handler.connection = win_busy
    assert handler._is_client_disconnected() is False
    assert win_busy.timeout_restores == [None]


def test_web_ui_http_endpoints_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("src.actions.registry.sys.platform", "linux")
    cfg_path = tmp_path / "ui_test.toml"
    cfg_path.write_text(render_default_config_toml(), encoding="utf-8")

    saved_callbacks: list[dict[str, list[Any]]] = []
    server = create_web_server(
        config_path=cfg_path,
        host="127.0.0.1",
        port=0,
        on_save=saved_callbacks.append,
        video_hub=None,
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]
    base_url = f"http://127.0.0.1:{port}"

    try:
        # Static HTML, CSS, JS
        with urllib.request.urlopen(f"{base_url}/") as resp:
            assert resp.status == 200
            assert "Aceno" in resp.read().decode("utf-8")

        with urllib.request.urlopen(f"{base_url}/styles.css") as resp:
            assert resp.status == 200 and "text/css" in resp.headers["Content-Type"]

        for icon_route in ("/aceno-logo.png", "/favicon.png"):
            with urllib.request.urlopen(f"{base_url}{icon_route}") as resp:
                assert resp.status == 200 and "image/png" in resp.headers["Content-Type"]
                assert resp.read().startswith(b"\x89PNG")

        with urllib.request.urlopen(f"{base_url}/app.js") as resp:
            assert resp.status == 200
            app_js_src = resp.read().decode("utf-8")
            assert "act.category_label" in app_js_src
            assert "gesture.family_label" in app_js_src
            assert "${act.name} —" not in app_js_src
            assert "(${gesture.name})" not in app_js_src

        # GET /api/state & GET /api/status
        with urllib.request.urlopen(f"{base_url}/api/state") as resp:
            state_payload = json.loads(resp.read().decode("utf-8"))
        assert state_payload["ok"] is True
        assert state_payload["preview_available"] is False
        assert state_payload["camera_status"] == "unavailable"
        assert state_payload["bindings"]

        with urllib.request.urlopen(f"{base_url}/api/status") as resp:
            status_payload = json.loads(resp.read().decode("utf-8"))
        assert status_payload == {"ok": True, "camera_status": "unavailable", "camera_message": ""}

        # GET /api/video without hub -> 404
        with pytest.raises(urllib.error.HTTPError) as exc_video:
            urllib.request.urlopen(f"{base_url}/api/video")
        assert exc_video.value.code == 404

        # POST /api/bindings valid update -> 200 + persists + triggers on_save
        new_payload = {
            "bindings": [
                {
                    "hand": "Left",
                    "gesture": "pinch",
                    "fingers": [1, 1, 0, 0, 0],
                    "action": "play_pause",
                    "invert": False,
                }
            ]
        }
        req = urllib.request.Request(
            f"{base_url}/api/bindings",
            data=json.dumps(new_payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req) as resp:
            post_res = json.loads(resp.read().decode("utf-8"))
        assert post_res["ok"] is True
        assert post_res["saved_count"] == 1
        assert len(saved_callbacks) == 1
        assert load_config(cfg_path).bindings["Left"][0].action == "play_pause"

        # POST invalid JSON -> 400
        bad_req = urllib.request.Request(
            f"{base_url}/api/bindings",
            data=b"{bad",
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_bad:
            urllib.request.urlopen(bad_req)
        assert exc_bad.value.code == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2.0)


def test_opencv_hud_renderer_and_cli_parse_args(
    fake_cv2_numpy: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delitem(sys.modules, "src.ui.opencv_hud", raising=False)
    opencv_hud = importlib.import_module("src.ui.opencv_hud")
    assert not hasattr(opencv_hud, "OpenCVVisualizer")

    lms = tuple(Landmark(0.5, 0.5, 0.0) for _ in range(21))
    snapshot = FrameSnapshot(
        frame_bgr=FakeImage(),
        hands=(HandData(label="Right", landmarks=lms),),
        active_hands=frozenset({"Right"}),
        feedback={"Right": ActionFeedback(text="VOLUME +", timestamp=1.0)},
        hud_feedback_duration_sec=0.4,
    )

    opencv_hud.render_annotated_frame(snapshot, now=1.2)
    assert fake_cv2_numpy.line_calls == len(opencv_hud.HAND_CONNECTIONS)
    assert fake_cv2_numpy.flip_calls == 1
    assert "Right" in fake_cv2_numpy.texts
    assert "VOLUME +" in fake_cv2_numpy.texts

    # Expired feedback text is omitted
    fake_cv2_numpy.texts.clear()
    opencv_hud.render_annotated_frame(snapshot, now=2.0)
    assert "VOLUME +" not in fake_cv2_numpy.texts

    # CLI argument parsing
    assert cli_main.parse_args([]).mode == "ui"
    edit_args = cli_main.parse_args(["--edit", "--port", "9090", "--no-browser"])
    assert edit_args.mode == "edit" and edit_args.port == 9090 and edit_args.no_browser is True
    cam_args = cli_main.parse_args(["--camera", "2", "--config", "custom.toml"])
    assert cam_args.camera == 2 and cam_args.config == Path("custom.toml")

    for bad_argv in (["--ui", "--edit"], ["--port", "-1"], ["--port", "70000"], ["--port", "abc"]):
        with pytest.raises(SystemExit):
            cli_main.parse_args(bad_argv)
