"""Core pipeline engine orchestrating camera, processing, detection, gestures, routing, actions, and UI."""

from __future__ import annotations

import time
from typing import Callable, Optional, Sequence

from src.actions.base import BaseAction
from src.actions.registry import create_actions
from src.camera.base import FrameSource
from src.settings.schema import AppConfig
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
        actions: dict[str, BaseAction],
        visualizer: Optional[BaseVisualizer] = None,
        hud_feedback_duration_sec: float = 0.4,
    ) -> None:
        self.camera = camera
        self.detector = detector
        self.frame_pipeline = frame_pipeline
        self.landmark_pipeline = landmark_pipeline
        self.gestures: list[BaseGesture] = list(gestures)
        self.router = router
        self.actions = actions
        self.visualizer = visualizer
        self.hud_feedback_duration_sec = hud_feedback_duration_sec
        self.feedback: dict[str, ActionFeedback] = {
            "Right": ActionFeedback(),
            "Left": ActionFeedback(),
        }

    def process_hands(self, hands: list[HandData]) -> tuple[set[str], list[str]]:
        """Runs landmark post-processing, evaluates gestures, and dispatches routed actions."""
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

                action_name = self.router.resolve(event)
                if action_name is None:
                    continue

                action = self.actions.get(action_name)
                if action is None:
                    continue

                action_text = action.execute()
                triggered_labels.append(action_text)
                if fb := self.feedback.get(hand.label):
                    fb.text = action_text
                    fb.color = action.color
                    fb.timestamp = time.monotonic()

        for label in ("Right", "Left"):
            if label not in present_labels:
                for gesture in self.gestures:
                    gesture.reset(label)
                self.landmark_pipeline.reset(label)

        return active_hands, triggered_labels

    def step(self) -> bool:
        """Executes one full pipeline iteration. Returns False when the loop should stop."""
        frame = self.camera.read()
        if frame is None:
            return False

        frame = self.frame_pipeline.process(frame)
        hands = self.detector.detect(frame.rgb)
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
        """Runs the capture-process-detect-act loop until stop_check or EOF/exit."""
        try:
            with self.camera, self.detector:
                while not (stop_check is not None and stop_check()):
                    if not self.step():
                        break
        finally:
            if self.visualizer is not None:
                self.visualizer.close()


def build_engine(app_config: AppConfig) -> GestureEngine:
    """Wires all default module implementations from an AppConfig."""
    from src.camera.opencv import OpenCVCamera
    from src.ui.opencv_hud import OpenCVVisualizer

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
    gestures = GestureRegistry().build_for_bindings(
        app_config.bindings, app_config.gestures
    )
    router = GestureRouter(app_config.bindings)
    actions = create_actions(app_config.actions)
    visualizer = OpenCVVisualizer(app_config.ui) if app_config.ui.show_preview else None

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
    )
