"""OpenCV VideoCapture implementation of FrameSource."""

from __future__ import annotations

import time
from typing import Optional

import cv2

from src.camera.base import FrameSource
from src.settings.schema import CameraConfig
from src.core.types import FrameData


class OpenCVCamera(FrameSource):
    """Captures BGR video frames using OpenCV VideoCapture."""

    def __init__(
        self,
        camera_cfg: Optional[CameraConfig] = None,
        *,
        index: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
    ) -> None:
        cfg = camera_cfg or CameraConfig()
        self.index = cfg.index if index is None else index
        self.width = cfg.width if width is None else width
        self.height = cfg.height if height is None else height
        self._cap: Optional[cv2.VideoCapture] = None

    def open(self) -> None:
        """Opens the configured OpenCV camera device and requests target dimensions."""
        cap = cv2.VideoCapture(self.index)
        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Could not open video camera (index {self.index}).")
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        self._cap = cap

    def read(self) -> Optional[FrameData]:
        """Reads the next BGR frame from the camera."""
        if self._cap is None:
            return None
        ret, frame = self._cap.read()
        if not ret:
            return None
        return FrameData(bgr=frame, timestamp_ms=int(time.monotonic() * 1000))

    def close(self) -> None:
        """Releases the OpenCV VideoCapture resource."""
        if self._cap is not None:
            self._cap.release()
            self._cap = None
