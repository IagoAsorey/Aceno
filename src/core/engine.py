"""Core pipeline engine orchestrating camera, processing, detection, gestures, routing, actions, and UI."""

from __future__ import annotations

from pathlib import Path
import sys
import threading
import time
from typing import Callable, Optional, Sequence

from src.actions.base import AxisAction, BaseAction, CallbackAction
from src.actions.registry import create_actions
from src.camera.base import FrameSource
from src.config.loader import load_config
from src.config.schema import AppConfig, BindingRule, GestureConfig
from src.core.types import ActionFeedback, FrameSnapshot, HandData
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

        self.actions.setdefault(
            "toggle_pause",
            CallbackAction(
                self.toggle_pause,
                label="PAUSED",
                color=(0, 165, 255),
            ),
        )
        self.actions.setdefault(
            "next_profile",
            CallbackAction(
                self.switch_profile,
                label="PROFILE",
                color=(255, 255, 0),
            ),
        )

    def toggle_pause(self) -> str:
        """Toggles paused state; while paused only 'toggle_pause' actions execute."""
        self.paused = not self.paused
        return "PAUSED" if self.paused else "RESUMED"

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
            new_bindings = self.profiles[target]
            self.router.bindings = {
                hand: list(rules) for hand, rules in new_bindings.items()
            }
            self.gestures = self._gesture_registry.build_for_bindings(
                self.router.bindings, self._gesture_cfg
            )
            self._missing_frames = {"Right": 0, "Left": 0}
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
            # Refresh mtime snapshot so direct callbacks (e.g. --web-ui) do not trigger a redundant disk reload.
            self._config_mtime_ns = self._read_config_mtime_ns()
            if self.active_profile != "default":
                return
            self.router.bindings = {hand: list(rules) for hand, rules in copied.items()}
            self.gestures = self._gesture_registry.build_for_bindings(
                self.router.bindings, self._gesture_cfg
            )
            self._missing_frames = {"Right": 0, "Left": 0}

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
                    action_name = rule.action
                    if self.paused and action_name != "toggle_pause":
                        continue

                    action = self.actions.get(action_name)
                    if action is None:
                        continue

                    if isinstance(action, AxisAction):
                        if rule.step is not None and action.step_spec is not None:
                            cache_key = (action_name, rule.step)
                            step_action = self._step_action_cache.get(cache_key)
                            if step_action is None:
                                step_action = action.with_step(rule.step)
                                self._step_action_cache[cache_key] = step_action
                            action = step_action
                        target_action = action.for_direction(
                            True if direction is None else direction
                        )
                    else:
                        target_action = action

                    action_text = target_action.execute()
                    triggered_labels.append(action_text)
                    if fb := self.feedback.get(hand.label):
                        fb.text = action_text
                        fb.color = target_action.color
                        fb.timestamp = self._clock()

            for label in ("Right", "Left"):
                if label in present_labels:
                    self._missing_frames[label] = 0
                else:
                    self._missing_frames[label] += 1
                    if self._missing_frames[label] > self.hand_missing_grace_frames:
                        for gesture in self.gestures:
                            gesture.reset(label)
                        self.landmark_pipeline.reset(label)

            return active_hands, triggered_labels

    def step(self) -> bool:
        """Executes one full pipeline iteration. Returns False when the loop should stop."""
        self._maybe_reload_config(self._clock())
        frame = self.camera.read()
        if frame is None:
            return False

        frame = self.frame_pipeline.process(frame)
        hands = self.detector.detect(frame.rgb)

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
                frame_bgr=frame.bgr,
                hands=tuple(hands),
                active_hands=frozenset(active_hands),
                feedback={
                    hand_label: ActionFeedback(
                        text=fb.text,
                        color=fb.color,
                        timestamp=fb.timestamp,
                    )
                    for hand_label, fb in self.feedback.items()
                },
                hud_feedback_duration_sec=self.hud_feedback_duration_sec,
            )
            if self.visualizer.render(snapshot):
                return False

        return True

    def run(self, stop_check: Optional[Callable[[], bool]] = None) -> None:
        """Runs the capture-process-detect-act loop with adaptive idle throttling."""
        self._last_hand_seen_ts = self._clock()
        self.is_idle = False
        try:
            with self.camera, self.detector:
                while not (stop_check is not None and stop_check()):
                    step_start = self._clock()
                    if not self.step():
                        break
                    if self.is_idle and self.idle_fps > 0:
                        remaining = (1.0 / self.idle_fps) - (self._clock() - step_start)
                        if remaining > 0:
                            self._sleep_fn(remaining)
        finally:
            if self.visualizer is not None:
                self.visualizer.close()


_UNSET = object()


def build_engine(
    app_config: AppConfig,
    config_path: Optional[Path] = None,
    visualizer: Optional[BaseVisualizer] | object = _UNSET,
) -> GestureEngine:
    """Wires all default module implementations from an AppConfig."""
    from src.camera.opencv import OpenCVCamera

    if app_config.detector.backend != "mediapipe":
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

    if visualizer is _UNSET:
        if app_config.ui.show_preview:
            from src.ui.opencv_hud import OpenCVVisualizer

            resolved_visualizer: Optional[BaseVisualizer] = OpenCVVisualizer(
                app_config.ui
            )
        else:
            resolved_visualizer = None
    else:
        resolved_visualizer = visualizer  # type: ignore[assignment]

    return GestureEngine(
        camera=camera,
        detector=detector,
        frame_pipeline=frame_pipeline,
        landmark_pipeline=landmark_pipeline,
        gestures=gestures,
        router=router,
        actions=actions,
        visualizer=resolved_visualizer,
        hud_feedback_duration_sec=app_config.ui.hud_feedback_duration_sec,
        hand_missing_grace_frames=app_config.gestures.dropout_grace_frames,
        idle_fps=app_config.camera.idle_fps,
        idle_timeout_sec=app_config.camera.idle_timeout_sec,
        gesture_cfg=app_config.gestures,
        gesture_registry=gesture_registry,
        profiles=app_config.profiles,
        config_path=config_path,
    )
