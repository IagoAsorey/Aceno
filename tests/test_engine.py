"""Tests for src.core.engine (GestureEngine and build_engine)."""

from __future__ import annotations

import inspect
import os
from pathlib import Path
from typing import Any, Optional

import pytest

from src.actions.base import ActionStepSpec, AxisAction, BaseAction
from src.config.schema import AppConfig, BindingRule, DetectorConfig
from src.core import engine as engine_mod
from src.core.types import FrameData, GestureEvent, HandData, Landmark
from src.gestures.base import BaseGesture
from src.processing.frame_pipeline import FramePipeline
from src.processing.landmark_pipeline import LandmarkPipeline
from src.routing.router import GestureRouter
from src.ui.base import BaseVisualizer
from tests.conftest import FakeClock


class _StubCamera:
    def __init__(self, frames: list[Any]) -> None:
        self.frames = list(frames)
        self.closed = False

    def open(self) -> None:
        return None

    def __enter__(self) -> _StubCamera:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def read(self) -> Optional[FrameData]:
        return self.frames.pop(0) if self.frames else None

    def close(self) -> None:
        self.closed = True


class _StubDetector:
    def __init__(self, hands_per_frame: list[list[HandData]]) -> None:
        self.hands_per_frame = list(hands_per_frame)
        self.closed = False

    def __enter__(self) -> _StubDetector:
        return self

    def __exit__(self, *_args: object) -> None:
        self.close()

    def detect(self, _rgb: Any) -> list[HandData]:
        return self.hands_per_frame.pop(0) if self.hands_per_frame else []

    def close(self) -> None:
        self.closed = True


class _StubGesture(BaseGesture):
    def __init__(self) -> None:
        self.resets: list[str] = []
        self.emit_event: Optional[GestureEvent] = None

    def update(self, _hand: HandData) -> tuple[bool, Optional[GestureEvent]]:
        if self.emit_event is not None:
            return True, self.emit_event
        return False, None

    def reset(self, hand_label: str) -> None:
        self.resets.append(hand_label)


class _RecordingLandmarkPipeline(LandmarkPipeline):
    def __init__(self) -> None:
        super().__init__([])
        self.resets: list[str] = []

    def reset(self, hand_label: str) -> None:
        self.resets.append(hand_label)


class _StubVisualizer(BaseVisualizer):
    def __init__(self, exit_after: Optional[int] = None) -> None:
        self.snapshots: list[Any] = []
        self.status_history: list[tuple[str, str]] = []
        self.closed = False
        self.exit_after = exit_after

    def set_camera_status(self, status: str, message: str = "") -> None:
        self.status_history.append((status, message))

    def render(self, snapshot: Any) -> bool:
        self.snapshots.append(snapshot)
        return self.exit_after is not None and len(self.snapshots) >= self.exit_after

    def close(self) -> None:
        self.closed = True


class _FakeLeafAction(BaseAction):
    def __init__(self, label: str, log: list[str]) -> None:
        self.label = label
        self._log = log

    def execute(self) -> str:
        self._log.append(self.label)
        return self.label


class _FakeAxisAction(AxisAction):
    def __init__(self, log: list[str], step: int = 10) -> None:
        self.step = step
        self.step_spec = ActionStepSpec(default=step, min_value=1, max_value=50)
        self._log = log
        self.positive = _FakeLeafAction(f"VOL+{step}", log)
        self.negative = _FakeLeafAction(f"VOL-{step}", log)
        self.with_step_calls: list[int] = []

    def with_step(self, step: int) -> _FakeAxisAction:
        self.with_step_calls.append(step)
        return _FakeAxisAction(self._log, step=step)


def test_engine_process_hands_pause_step_cache_and_one_shot_resets(
    fake_clock: FakeClock,
) -> None:
    exec_log: list[str] = []
    gesture = _StubGesture()
    lm_pipe = _RecordingLandmarkPipeline()
    axis_action = _FakeAxisAction(exec_log)

    rule_vol = BindingRule(gesture="pinch_wheel", action="volume", step=25)
    rule_single = BindingRule(gesture="pinch", action="volume_up")
    rule_alt = BindingRule(gesture="pose", action="volume_up")

    engine = engine_mod.GestureEngine(
        camera=_StubCamera([]),
        detector=_StubDetector([]),
        frame_pipeline=FramePipeline([]),
        landmark_pipeline=lm_pipe,
        gestures=[gesture],
        router=GestureRouter({"Right": [rule_vol, rule_single]}),
        actions={"volume": axis_action, "volume_up": _FakeLeafAction("UP", exec_log)},
        hand_missing_grace_frames=1,
        clock=fake_clock,
        sleep_fn=lambda _s: None,
        profiles={"presentation": {"Right": [rule_alt]}},
    )

    assert "toggle_pause" not in engine.actions
    assert "next_profile" not in engine.actions

    right_hand = HandData(label="Right", landmarks=(Landmark(0.5, 0.5, 0.0),))
    left_hand = HandData(label="Left", landmarks=(Landmark(0.5, 0.5, 0.0),))

    # Step cache avoids repeated with_step calls
    gesture.emit_event = GestureEvent(hand_label="Right", name="pinch_wheel_right")
    assert engine.process_hands([right_hand])[1] == ["VOL+25"]
    assert engine.process_hands([right_hand])[1] == ["VOL+25"]
    assert axis_action.with_step_calls == [25]

    # Pause blocks routed actions until resumed
    assert engine.toggle_pause() == "PAUSED"
    assert engine.process_hands([right_hand])[1] == []
    gesture.emit_event = GestureEvent(hand_label="Right", name="pinch")
    assert engine.process_hands([right_hand])[1] == []
    assert engine.toggle_pause() == "RESUMED"
    assert engine.paused is False
    assert engine.process_hands([right_hand])[1] == ["UP"]

    # Missing-hand resets fire ONCE when crossing grace_frames=1
    gesture.emit_event = None
    engine.process_hands([right_hand, left_hand])
    lm_pipe.resets.clear()
    gesture.resets.clear()

    engine.process_hands([right_hand])  # Left absent frame 1 (grace)
    assert gesture.resets == []
    engine.process_hands([right_hand])  # Left absent frame 2 -> resets Left once
    assert gesture.resets == ["Left"] and lm_pipe.resets == ["Left"]
    engine.process_hands([right_hand])  # Subsequent absent frame does NOT re-reset Left
    assert gesture.resets == ["Left"] and lm_pipe.resets == ["Left"]

    # Switch profile & reload_bindings behavior
    assert engine.switch_profile() == "PROFILE: PRESENTATION"
    assert engine.router.bindings["Right"] == [rule_alt]

    new_default = BindingRule(gesture="pinch", action="volume_up")
    engine.reload_bindings({"Any": [new_default]})
    assert engine._step_action_cache == {}
    assert engine.router.bindings["Right"] == [rule_alt]  # active profile preserved

    assert engine.switch_profile("default") == "PROFILE: DEFAULT"
    assert engine.router.bindings["Any"] == [new_default]

    with pytest.raises(ValueError, match="Unknown profile"):
        engine.switch_profile("nonexistent")


def test_engine_live_config_reload_and_invalid_toml_recovery(
    tmp_path: Path, fake_clock: FakeClock
) -> None:
    cfg_path = tmp_path / "live.toml"
    cfg_path.write_text(
        '[[bindings.Right]]\ngesture = "pinch"\nfingers = [1, 1, 0, 0, 0]\naction = "play_pause"\n',
        encoding="utf-8",
    )
    base_ns = cfg_path.stat().st_mtime_ns

    engine = engine_mod.GestureEngine(
        camera=_StubCamera([]),
        detector=_StubDetector([]),
        frame_pipeline=FramePipeline([]),
        landmark_pipeline=LandmarkPipeline([]),
        gestures=[],
        router=GestureRouter({}),
        actions={},
        config_path=cfg_path,
        reload_check_interval_sec=0.5,
        clock=fake_clock,
    )

    # Corrupt TOML write is caught with warning instead of crashing engine
    cfg_path.write_text("[[[invalid toml", encoding="utf-8")
    os.utime(cfg_path, ns=(base_ns + 1_000_000_000, base_ns + 1_000_000_000))
    fake_clock.advance(1.0)
    engine._maybe_reload_config(fake_clock())
    assert engine.router.bindings == {}

    # Valid update reloads bindings on next check interval
    cfg_path.write_text(
        '[[bindings.Left]]\ngesture = "pose"\nfingers = [0, 1, 0, 0, 0]\naction = "mic_mute"\n',
        encoding="utf-8",
    )
    os.utime(cfg_path, ns=(base_ns + 2_000_000_000, base_ns + 2_000_000_000))
    fake_clock.advance(1.0)
    engine._maybe_reload_config(fake_clock())
    assert engine.router.bindings["Left"][0].action == "mic_mute"


def test_engine_run_idle_throttling_and_cleanup() -> None:
    assert not hasattr(engine_mod, "_UNSET")
    assert inspect.signature(engine_mod.build_engine).parameters["visualizer"].default is None

    t = [0.0]
    sleeps: list[float] = []

    def advancing_clock() -> float:
        val = t[0]
        t[0] += 0.6
        return val

    cam = _StubCamera([FrameData(bgr="f1"), FrameData(bgr="f2"), FrameData(bgr="f3")])
    det = _StubDetector([[], [], []])
    vis = _StubVisualizer()

    engine = engine_mod.GestureEngine(
        camera=cam,
        detector=det,
        frame_pipeline=FramePipeline([]),
        landmark_pipeline=LandmarkPipeline([]),
        gestures=[],
        router=GestureRouter({}),
        actions={},
        visualizer=vis,
        idle_fps=5.0,
        idle_timeout_sec=1.0,
        clock=advancing_clock,
        sleep_fn=lambda sec: sleeps.append(sec),
        reconnect_camera=False,
    )
    engine.run()

    assert cam.closed and det.closed and vis.closed
    assert engine.is_idle is True
    assert len(vis.snapshots) == 3

    # Unknown detector backend fails cleanly in build_engine
    with pytest.raises(ValueError, match="Unknown detector backend"):
        engine_mod.build_engine(AppConfig(detector=DetectorConfig(backend="unknown")))


def test_engine_camera_recovery_startup_and_mid_session_backoff(
    fake_clock: FakeClock,
) -> None:
    class _FlakyCamera:
        def __init__(self) -> None:
            self.open_calls = 0
            self.close_calls = 0
            self.frames_remaining = 0

        def __enter__(self) -> _FlakyCamera:
            self.open()
            return self

        def __exit__(self, *_args: object) -> None:
            self.close()

        def open(self) -> None:
            self.open_calls += 1
            # Fail first 2 startup opens, then recover on 3rd; fail 4th after mid-session drop
            if self.open_calls in (1, 2, 4):
                raise RuntimeError("camera busy")
            self.frames_remaining = 1 if self.open_calls == 3 else 2

        def read(self) -> Optional[FrameData]:
            if self.frames_remaining > 0:
                self.frames_remaining -= 1
                return FrameData(bgr=f"frame-{self.open_calls}-{self.frames_remaining}")
            return None

        def close(self) -> None:
            self.close_calls += 1

    cam = _FlakyCamera()
    det = _StubDetector([[], [], []])
    vis = _StubVisualizer(exit_after=3)
    gesture = _StubGesture()
    lm_pipe = _RecordingLandmarkPipeline()

    def sleep_advance(sec: float) -> None:
        fake_clock.advance(sec)

    engine = engine_mod.GestureEngine(
        camera=cam,
        detector=det,
        frame_pipeline=FramePipeline([]),
        landmark_pipeline=lm_pipe,
        gestures=[gesture],
        router=GestureRouter({}),
        actions={},
        visualizer=vis,
        idle_fps=0.0,
        clock=fake_clock,
        sleep_fn=sleep_advance,
        reconnect_camera=True,
        camera_retry_interval_sec=10.0,
        max_camera_read_failures=3,
    )
    engine.run()

    assert cam.open_calls == 5
    assert cam.close_calls >= 4
    assert det.closed and vis.closed
    assert len(vis.snapshots) == 3
    assert [s for s, _ in vis.status_history] == ["waiting", "active", "waiting", "active"]
    assert gesture.resets == ["Right", "Left"]
    assert lm_pipe.resets == ["Right", "Left"]

    # Immediate exit during 10s camera retry sleep when stop_check trips
    class _AlwaysBusyCamera(_FlakyCamera):
        def open(self) -> None:
            self.open_calls += 1
            raise RuntimeError("still busy")

    busy_cam = _AlwaysBusyCamera()
    busy_vis = _StubVisualizer()
    sleeps: list[float] = []
    stop_flag = [False]

    def stop_after_first_sleep(sec: float) -> None:
        sleeps.append(sec)
        fake_clock.advance(sec)
        stop_flag[0] = True

    engine_stop = engine_mod.GestureEngine(
        camera=busy_cam,
        detector=_StubDetector([]),
        frame_pipeline=FramePipeline([]),
        landmark_pipeline=LandmarkPipeline([]),
        gestures=[],
        router=GestureRouter({}),
        actions={},
        visualizer=busy_vis,
        clock=fake_clock,
        sleep_fn=stop_after_first_sleep,
        reconnect_camera=True,
        camera_retry_interval_sec=10.0,
    )
    engine_stop.run(stop_check=lambda: stop_flag[0])
    assert busy_cam.open_calls == 1
    assert len(sleeps) == 1 and sleeps[0] <= 0.25
