"""OpenCV VideoCapture implementation of FrameSource."""

from __future__ import annotations

import sys
import time
from typing import Optional

import cv2

from src.camera.base import FrameSource
from src.core.types import FrameData
from src.settings.schema import CameraConfig


class OpenCVCamera(FrameSource):
    """Captures BGR video frames using OpenCV VideoCapture."""

    def __init__(
        self,
        camera_cfg: Optional[CameraConfig] = None,
        *,
        index: Optional[int] = None,
        width: Optional[int] = None,
        height: Optional[int] = None,
        fps: Optional[int] = None,
        fourcc: Optional[str] = None,
        buffer_size: Optional[int] = None,
        use_v4l2: Optional[bool] = None,
    ) -> None:
        cfg = camera_cfg or CameraConfig()
        self.index = cfg.index if index is None else index
        self.width = cfg.width if width is None else width
        self.height = cfg.height if height is None else height
        self.fps = cfg.fps if fps is None else fps
        self.fourcc = cfg.fourcc if fourcc is None else fourcc
        self.buffer_size = cfg.buffer_size if buffer_size is None else buffer_size
        self.use_v4l2 = cfg.use_v4l2 if use_v4l2 is None else use_v4l2
        self._cap: Optional[cv2.VideoCapture] = None

    def open(self) -> None:
        """Opens the configured OpenCV camera device with low-latency capture settings."""
        cap: Optional[cv2.VideoCapture] = None
        if self.use_v4l2 and sys.platform == "linux" and hasattr(cv2, "CAP_V4L2"):
            cap = cv2.VideoCapture(self.index, cv2.CAP_V4L2)
            if not cap.isOpened():
                cap.release()
                cap = None

        if cap is None:
            cap = cv2.VideoCapture(self.index)

        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Could not open video camera (index {self.index}).")

        if self.fourcc and len(self.fourcc) == 4:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*self.fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        if self.fps > 0:
            cap.set(cv2.CAP_PROP_FPS, self.fps)
        if self.buffer_size > 0:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, self.buffer_size)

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
