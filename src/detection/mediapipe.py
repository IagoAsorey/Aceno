"""MediaPipe Tasks HandLandmarker backend implementation."""

from __future__ import annotations

from pathlib import Path
import time
from typing import Optional
import urllib.request

import mediapipe as mp
from mediapipe.tasks import python as mp_python
from mediapipe.tasks.python import vision
import numpy as np

from src.settings.schema import DetectorConfig
from src.core.types import HandData, Landmark
from src.detection.base import HandDetectorBackend


class MediaPipeHandDetector(HandDetectorBackend):
    """Encapsulates MediaPipe HandLandmarker inference and converts output to HandData."""

    def __init__(self, detector_cfg: Optional[DetectorConfig] = None) -> None:
        cfg = detector_cfg or DetectorConfig()
        self.model_path = Path(cfg.model_path)
        self.model_url = cfg.model_url
        self._ensure_model()

        options = vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(self.model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=cfg.max_num_hands,
            min_hand_detection_confidence=cfg.min_detection_confidence,
            min_hand_presence_confidence=cfg.min_presence_confidence,
            min_tracking_confidence=cfg.min_tracking_confidence,
        )
        self.landmarker = vision.HandLandmarker.create_from_options(options)
        self._last_timestamp_ms = 0

    def _ensure_model(self) -> None:
        """Downloads the official MediaPipe hand_landmarker.task bundle atomically if missing."""
        if self.model_path.is_file() and self.model_path.stat().st_size > 0:
            return

        print(f"Downloading MediaPipe model to {self.model_path}...")
        self.model_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = self.model_path.with_suffix(".task.tmp")
        try:
            urllib.request.urlretrieve(self.model_url, str(tmp_path))
            tmp_path.replace(self.model_path)
            print("Model downloaded successfully.")
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise

    def detect(self, frame_rgb: np.ndarray) -> list[HandData]:
        """Runs hand landmark detection on an RGB frame and returns HandData objects."""
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=frame_rgb)
        timestamp_ms = max(int(time.monotonic() * 1000), self._last_timestamp_ms + 1)
        self._last_timestamp_ms = timestamp_ms

        result = self.landmarker.detect_for_video(mp_image, timestamp_ms)
        if not result or not result.hand_landmarks:
            return []

        hands: list[HandData] = []
        seen_labels: set[str] = set()

        for idx, hand_landmarks in enumerate(result.hand_landmarks):
            # MediaPipe assumes an unflipped camera frame and classifies the user's
            # physical hands directly as "Right" or "Left".
            mp_label = result.handedness[idx][0].category_name
            hand_label = "Right" if mp_label == "Right" else "Left"

            # Prevent duplicate hand classifications in the same frame from conflicting
            if hand_label in seen_labels:
                continue
            seen_labels.add(hand_label)

            landmarks = tuple(
                Landmark(x=float(lm.x), y=float(lm.y), z=float(getattr(lm, "z", 0.0)))
                for lm in hand_landmarks
            )
            hands.append(
                HandData(
                    label=hand_label,
                    landmarks=landmarks,
                    wrist_y=landmarks[0].y,
                )
            )

        return hands

    def close(self) -> None:
        """Releases underlying MediaPipe C++ resources."""
        if getattr(self, "landmarker", None) is not None:
            self.landmarker.close()
            self.landmarker = None
