"""MediaPipe Tasks HandLandmarker backend implementation."""

from __future__ import annotations

from pathlib import Path
import shutil
import time
from typing import TYPE_CHECKING, Any, Callable, Optional
import urllib.request

from src.config.schema import DetectorConfig
from src.core.types import HandData, Landmark
from src.detection.base import HandDetectorBackend

if TYPE_CHECKING:
    import numpy as np


def ensure_model_file(
    model_path: Path,
    model_url: str,
    timeout: float = 30.0,
) -> Path:
    """Downloads the MediaPipe model file atomically if missing or empty."""
    if model_path.is_file() and model_path.stat().st_size > 0:
        return model_path

    print(f"Downloading MediaPipe model to {model_path}...")
    model_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = model_path.with_name(f"{model_path.name}.tmp")
    try:
        with urllib.request.urlopen(model_url, timeout=timeout) as response:
            with tmp_path.open("wb") as out_file:
                shutil.copyfileobj(response, out_file)

        if not tmp_path.is_file() or tmp_path.stat().st_size == 0:
            raise RuntimeError(f"Downloaded MediaPipe model is empty: {model_url}")

        tmp_path.replace(model_path)
        print("Model downloaded successfully.")
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return model_path


def _parse_hand_results(result: Any) -> list[HandData]:
    """Converts a MediaPipe HandLandmarkerResult into normalized HandData entries."""
    hand_landmarks_list = getattr(result, "hand_landmarks", None) if result else None
    if not hand_landmarks_list:
        return []

    handedness_list = getattr(result, "handedness", None) or []
    hands: list[HandData] = []
    seen_labels: set[str] = set()

    for idx, hand_landmarks in enumerate(hand_landmarks_list):
        if idx >= len(handedness_list) or not handedness_list[idx]:
            continue

        # MediaPipe assumes an unflipped camera frame and classifies the user's
        # physical hands directly as "Right" or "Left".
        mp_label = handedness_list[idx][0].category_name
        hand_label = "Right" if mp_label == "Right" else "Left"

        # Prevent duplicate hand classifications in the same frame from conflicting.
        if hand_label in seen_labels:
            continue
        seen_labels.add(hand_label)

        landmarks = tuple(
            Landmark(x=float(lm.x), y=float(lm.y), z=float(getattr(lm, "z", 0.0)))
            for lm in hand_landmarks
        )
        hands.append(HandData(label=hand_label, landmarks=landmarks))

    return hands


class MediaPipeHandDetector(HandDetectorBackend):
    """Encapsulates MediaPipe HandLandmarker inference and converts output to HandData."""

    def __init__(
        self,
        detector_cfg: Optional[DetectorConfig] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        cfg = detector_cfg or DetectorConfig()
        self.model_path = ensure_model_file(Path(cfg.model_path), cfg.model_url)
        self.model_url = cfg.model_url
        self._clock = clock

        import mediapipe as mp
        from mediapipe.tasks import python as mp_python
        from mediapipe.tasks.python import vision

        self._mp: Any = mp
        options = vision.HandLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(self.model_path)),
            running_mode=vision.RunningMode.VIDEO,
            num_hands=cfg.max_num_hands,
            min_hand_detection_confidence=cfg.min_detection_confidence,
            min_hand_presence_confidence=cfg.min_presence_confidence,
            min_tracking_confidence=cfg.min_tracking_confidence,
        )
        self.landmarker: Any = vision.HandLandmarker.create_from_options(options)
        self._last_timestamp_ms = 0

    def detect(self, frame_rgb: np.ndarray) -> list[HandData]:
        """Runs hand landmark detection on an RGB frame and returns HandData objects."""
        if self.landmarker is None:
            raise RuntimeError("MediaPipeHandDetector is closed.")

        mp_image = self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=frame_rgb)
        timestamp_ms = max(int(self._clock() * 1000), self._last_timestamp_ms + 1)
        self._last_timestamp_ms = timestamp_ms

        result = self.landmarker.detect_for_video(mp_image, timestamp_ms)
        return _parse_hand_results(result)

    def close(self) -> None:
        """Releases underlying MediaPipe C++ resources."""
        if getattr(self, "landmarker", None) is not None:
            self.landmarker.close()
            self.landmarker = None
