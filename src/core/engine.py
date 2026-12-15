"""Core pipeline engine orchestrating camera, processing, detection, gestures, routing, actions, and UI."""

from __future__ import annotations

import math
from pathlib import Path
import sys
import threading
import time
from typing import Callable, Optional, Sequence

from src.actions.base import AxisAction, BaseAction
from src.actions.registry import create_actions
from src.camera.base import FrameSource
from src.config.loader import load_config
from src.config.schema import AppConfig, BindingRule, GestureConfig
from src.core.types import ActionFeedback, FrameData, FrameSnapshot, HandData
from src.detection.base import HandDetectorBackend
from src.gestures.base import BaseGesture
from src.gestures.registry import GestureRegistry
from src.processing.frame_pipeline import FramePipeline, build_frame_pipeline
from src.processing.landmark_pipeline import (
    LandmarkPipeline,
    build_landmark_pipeline,
)
from src.routing.router import GestureRouter
from src.ui.base import BaseVisualizer


class GestureEngine:
    """Orchestrates the end-to-end gesture control pipeline."""

    def __init__(
        self,
        camera: FrameSource,
        detector: HandDetectorBackend,
        frame_pipeline: FramePipeline,
        landmark_pipeline: LandmarkPipeline,
        gestures: Sequence[BaseGesture],
        router: GestureRouter,
        actions: dict[str, BaseAction | AxisAction],
        visualizer: Optional[BaseVisualizer] = None,
        hud_feedback_duration_sec: float = 0.4,
        hand_missing_grace_frames: int = 3,
        idle_fps: float = 5.0,
        idle_timeout_sec: float = 10.0,
        clock: Callable[[], float] = time.monotonic,
        sleep_fn: Callable[[float], None] = time.sleep,
        gesture_cfg: Optional[GestureConfig] = None,
        gesture_registry: Optional[GestureRegistry] = None,
        profiles: Optional[dict[str, dict[str, list[BindingRule]]]] = None,
        config_path: Optional[Path] = None,
        reload_check_interval_sec: float = 0.5,
        reconnect_camera: bool = True,
        camera_retry_interval_sec: float = 10.0,
        max_camera_read_failures: int = 3,
    ) -> None:
        self.camera = camera
        self.detector = detector
        self.frame_pipeline = frame_pipeline
        self.landmark_pipeline = landmark_pipeline
        self.gestures: list[BaseGesture] = list(gestures)
        self.router = router
        self.actions: dict[str, BaseAction | AxisAction] = dict(actions)
        self.visualizer = visualizer
        self.hud_feedback_duration_sec = hud_feedback_duration_sec
        self.hand_missing_grace_frames = max(0, hand_missing_grace_frames)
        self.idle_fps = idle_fps
        self.idle_timeout_sec = idle_timeout_sec
        self._clock = clock
        self._sleep_fn = sleep_fn
        self._gesture_cfg = gesture_cfg or GestureConfig()
        self._gesture_registry = gesture_registry or GestureRegistry()
        self._config_path = Path(config_path) if config_path is not None else None
        self._reload_check_interval_sec = max(0.0, reload_check_interval_sec)
        self._last_reload_check_ts: Optional[float] = None
        self._config_mtime_ns: Optional[int] = self._read_config_mtime_ns()
        self.reconnect_camera: bool = bool(reconnect_camera)
        self._camera_retry_interval_sec: float = max(0.1, float(camera_retry_interval_sec))
        self._max_camera_read_failures: int = max(1, int(max_camera_read_failures))
        self.camera_status: str = "starting"
        self.camera_status_message: str = ""
        self._step_action_cache: dict[tuple[str, int], AxisAction] = {}
        self._state_lock = threading.RLock()
        self._missing_frames: dict[str, int] = {"Right": 0, "Left": 0}
        self._last_hand_seen_ts: Optional[float] = None
        self.is_idle: bool = False
        self.paused: bool = False
        self.feedback: dict[str, ActionFeedback] = {
            "Right": ActionFeedback(),
            "Left": ActionFeedback(),
        }

        self.profiles: dict[str, dict[str, list[BindingRule]]] = {
            "default": {
                hand: list(rules) for hand, rules in self.router.bindings.items()
            }
        }
        for profile_name, profile_bindings in (profiles or {}).items():
            self.profiles[profile_name] = {
                hand: list(rules) for hand, rules in profile_bindings.items()
            }
        self.active_profile: str = "default"

    def toggle_pause(self) -> str:
        """Toggles paused state; while paused no gesture-routed actions execute."""
        with self._state_lock:
            self.paused = not self.paused
            return "PAUSED" if self.paused else "RESUMED"

    def _apply_active_bindings(self, bindings: dict[str, list[BindingRule]]) -> None:
        """Replaces active router bindings, rebuilds gesture recognizers, and resets missing counts."""
        self.router.set_bindings(bindings)
        self.gestures = self._gesture_registry.build_for_bindings(
            self.router.bindings, self._gesture_cfg
        )
        self._missing_frames = {"Right": 0, "Left": 0}

    def switch_profile(self, profile_name: Optional[str] = None) -> str:
        """Switches to the given profile name or cycles to the next configured profile."""
        with self._state_lock:
            names = list(self.profiles.keys())
            if profile_name is not None:
                if profile_name not in self.profiles:
                    raise ValueError(
                        f"Unknown profile '{profile_name}'. Available: {names}"
                    )
                target = profile_name
            else:
                idx = names.index(self.active_profile)
                target = names[(idx + 1) % len(names)]

            self.active_profile = target
            self._apply_active_bindings(self.profiles[target])
            return f"PROFILE: {self.active_profile.upper()}"

    def _read_config_mtime_ns(self) -> Optional[int]:
        """Returns the current nanosecond mtime of the watched config file, if available."""
        if self._config_path is None:
            return None
        try:
            return self._config_path.stat().st_mtime_ns
        except OSError:
            return None

    def reload_bindings(self, new_bindings: dict[str, list[BindingRule]]) -> None:
        """Applies updated default bindings and rebuilds recognizers when default profile is active."""
        with self._state_lock:
            copied = {hand: list(rules) for hand, rules in new_bindings.items()}
            self.profiles["default"] = copied
            self._step_action_cache.clear()
            # Refresh mtime snapshot so direct callbacks (e.g. --ui) do not trigger a redundant disk reload.
            self._config_mtime_ns = self._read_config_mtime_ns()
            if self.active_profile != "default":
                return
            self._apply_active_bindings(copied)

    def _maybe_reload_config(self, now: float) -> None:
        """Reloads bindings from disk if the config file modification timestamp changed."""
        if self._config_path is None:
            return
        if (
            self._last_reload_check_ts is not None
            and (now - self._last_reload_check_ts) < self._reload_check_interval_sec
        ):
            return
        self._last_reload_check_ts = now

        current_mtime_ns = self._read_config_mtime_ns()
        if current_mtime_ns is None or current_mtime_ns == self._config_mtime_ns:
            return

        try:
            reloaded = load_config(self._config_path)
            self.reload_bindings(reloaded.bindings)
        except Exception as exc:
            print(f"Warning: failed to reload config '{self._config_path}': {exc}", file=sys.stderr)
        finally:
            self._config_mtime_ns = current_mtime_ns

    def _resolve_target_action(
        self,
        action_name: str,
        direction: Optional[bool],
        step: Optional[int],
    ) -> Optional[BaseAction]:
        """Resolves a concrete executable BaseAction, applying cached axis step overrides."""
        action = self.actions.get(action_name)
        if action is None:
            return None
        if isinstance(action, AxisAction):
            if step is not None and action.step_spec is not None:
                cache_key = (action_name, step)
                step_action = self._step_action_cache.get(cache_key)
                if step_action is None:
                    step_action = action.with_step(step)
                    self._step_action_cache[cache_key] = step_action
                action = step_action
            return action.for_direction(True if direction is None else direction)
        return action

    def process_hands(self, hands: list[HandData]) -> tuple[set[str], list[str]]:
        """Runs landmark post-processing, evaluates gestures, and dispatches routed actions."""
        with self._state_lock:
            processed_hands = self.landmark_pipeline.process(hands)
            hands[:] = processed_hands
            active_hands: set[str] = set()
            triggered_labels: list[str] = []
            present_labels = {hand.label for hand in processed_hands}

            for hand in processed_hands:
                for gesture in self.gestures:
                    is_active, event = gesture.update(hand)
                    if is_active:
                        active_hands.add(hand.label)
                    if event is None:
                        continue

                    resolved = self.router.resolve_rule(event)
                    if resolved is None:
                        continue

                    rule, direction = resolved
                    if self.paused:
                        continue

                    target_action = self._resolve_target_action(
                        rule.action, direction, rule.step
                    )
                    if target_action is None:
                        continue

                    action_text = target_action.execute()
                    triggered_labels.append(action_text)
                    if fb := self.feedback.get(hand.label):
                        fb.text = action_text
                        fb.timestamp = self._clock()

            for label in ("Right", "Left"):
                if label in present_labels:
                    self._missing_frames[label] = 0
                elif self._missing_frames[label] <= self.hand_missing_grace_frames:
                    self._missing_frames[label] += 1
                    if self._missing_frames[label] > self.hand_missing_grace_frames:
                        for gesture in self.gestures:
                            gesture.reset(label)
                        self.landmark_pipeline.reset(label)

            return active_hands, triggered_labels

    def _set_camera_status(self, status: str, message: str = "") -> None:
        """Records camera status and forwards state changes to the active visualizer."""
        if status == self.camera_status and message == self.camera_status_message:
            return
        self.camera_status = status
        self.camera_status_message = message
        if self.visualizer is not None:
            self.visualizer.set_camera_status(status, message)

    def _reset_all_hands(self) -> None:
        """Clears cached gesture and smoothing state for both hands."""
        for label in ("Right", "Left"):
            for gesture in self.gestures:
                gesture.reset(label)
            self.landmark_pipeline.reset(label)
            self._missing_frames[label] = 0

    def _process_frame(self, frame: FrameData) -> bool:
        """Processes one captured frame through detection, gestures, and UI rendering."""
        processed_frame = self.frame_pipeline.process(frame)
        hands = self.detector.detect(processed_frame.rgb)

        now = self._clock()
        if hands:
            self._last_hand_seen_ts = now
            self.is_idle = False
        else:
            if self._last_hand_seen_ts is None:
                self._last_hand_seen_ts = now
            self.is_idle = (
                self.idle_fps > 0
                and self.idle_timeout_sec >= 0
                and (now - self._last_hand_seen_ts) >= self.idle_timeout_sec
            )

        active_hands, _ = self.process_hands(hands)

        if self.visualizer is not None:
            snapshot = FrameSnapshot(
                frame_bgr=processed_frame.bgr,
                hands=tuple(hands),
                active_hands=frozenset(active_hands),
                feedback={
                    hand_label: ActionFeedback(
                        text=fb.text,
                        timestamp=fb.timestamp,
                    )
                    for hand_label, fb in self.feedback.items()
                },
                hud_feedback_duration_sec=self.hud_feedback_duration_sec,
            )
            if self.visualizer.render(snapshot):
                return False

        return True

    def step(self) -> bool:
        """Executes one full pipeline iteration. Returns False when the loop should stop."""
        self._maybe_reload_config(self._clock())
        frame = self.camera.read()
        if frame is None:
            return False
        return self._process_frame(frame)

    def _sleep_interruptible(
        self,
        until_ts: float,
        stop_check: Optional[Callable[[], bool]],
    ) -> None:
        """Sleeps in short slices until `until_ts` so shutdown stays responsive."""
        remaining = until_ts - self._clock()
        if remaining > 0 and not (stop_check is not None and stop_check()):
            self._sleep_fn(min(0.25, remaining))

    def run(self, stop_check: Optional[Callable[[], bool]] = None) -> None:
        """Runs the capture-process-detect-act loop with adaptive idle throttling and camera recovery."""
        self._last_hand_seen_ts = self._clock()
        self.is_idle = False
        camera_open = False
        next_retry_ts = -math.inf
        consecutive_read_failures = 0
        logged_waiting = False

        try:
            with self.detector:
                while not (stop_check is not None and stop_check()):
                    now = self._clock()
                    self._maybe_reload_config(now)

                    if not camera_open:
                        if now >= next_retry_ts:
                            try:
                                self.camera.open()
                                camera_open = True
                                consecutive_read_failures = 0
                                self._last_hand_seen_ts = self._clock()
                                self.is_idle = False
                                self._set_camera_status("active")
                                if logged_waiting:
                                    print("Camera reconnected.", file=sys.stderr)
                                    logged_waiting = False
                            except (RuntimeError, OSError) as exc:
                                self.camera.close()
                                if not self.reconnect_camera:
                                    raise exc
                                retry_sec = self._camera_retry_interval_sec
                                msg = (
                                    "Camera is busy or unavailable. "
                                    f"Retrying every {int(round(retry_sec))}s..."
                                )
                                self._set_camera_status("waiting", msg)
                                if not logged_waiting:
                                    print(f"Warning: {exc} {msg}", file=sys.stderr)
                                    logged_waiting = True
                                next_retry_ts = self._clock() + retry_sec
                        if not camera_open:
                            self._sleep_interruptible(next_retry_ts, stop_check)
                            continue

                    step_start = self._clock()
                    try:
                        frame = self.camera.read()
                    except (RuntimeError, OSError):
                        frame = None

                    if frame is None:
                        consecutive_read_failures += 1
                        if not self.reconnect_camera:
                            break
                        if consecutive_read_failures >= self._max_camera_read_failures:
                            self.camera.close()
                            self._reset_all_hands()
                            camera_open = False
                            consecutive_read_failures = 0
                            retry_sec = self._camera_retry_interval_sec
                            msg = (
                                "Camera is busy or unavailable. "
                                f"Retrying every {int(round(retry_sec))}s..."
                            )
                            self._set_camera_status("waiting", msg)
                            if not logged_waiting:
                                print(f"Warning: {msg}", file=sys.stderr)
                                logged_waiting = True
                            next_retry_ts = self._clock() + retry_sec
                        else:
                            self._sleep_fn(0.05)
                        continue

                    consecutive_read_failures = 0
                    if not self._process_frame(frame):
                        break
                    if self.is_idle and self.idle_fps > 0:
                        remaining = (1.0 / self.idle_fps) - (self._clock() - step_start)
                        if remaining > 0:
                            self._sleep_fn(remaining)
        finally:
            self.camera.close()
            if self.visualizer is not None:
                self.visualizer.close()


def build_engine(
    app_config: AppConfig,
    config_path: Optional[Path] = None,
    visualizer: Optional[BaseVisualizer] = None,
) -> GestureEngine:
    """Wires all default module implementations from an AppConfig."""
    from src.camera.opencv import OpenCVCamera

    detector_backend = app_config.detector.backend.strip().lower()
    if detector_backend != "mediapipe":
        raise ValueError(f"Unknown detector backend: '{app_config.detector.backend}'")

    from src.detection.mediapipe import MediaPipeHandDetector

    camera = OpenCVCamera(app_config.camera)
    detector = MediaPipeHandDetector(app_config.detector)
    frame_pipeline = build_frame_pipeline(
        app_config.processing.frame_processors,
        app_config.camera,
        app_config.processing,
    )
    landmark_pipeline = build_landmark_pipeline(
        app_config.processing.landmark_processors,
        app_config.processing,
    )
    gesture_registry = GestureRegistry()
    gestures = gesture_registry.build_for_bindings(
        app_config.bindings, app_config.gestures
    )
    router = GestureRouter(app_config.bindings)
    actions = create_actions(app_config.actions)

    return GestureEngine(
        camera=camera,
        detector=detector,
        frame_pipeline=frame_pipeline,
        landmark_pipeline=landmark_pipeline,
        gestures=gestures,
        router=router,
        actions=actions,
        visualizer=visualizer,
        hud_feedback_duration_sec=app_config.ui.hud_feedback_duration_sec,
        hand_missing_grace_frames=app_config.gestures.dropout_grace_frames,
        idle_fps=app_config.camera.idle_fps,
        idle_timeout_sec=app_config.camera.idle_timeout_sec,
        gesture_cfg=app_config.gestures,
        gesture_registry=gesture_registry,
        profiles=app_config.profiles,
        config_path=config_path,
    )
