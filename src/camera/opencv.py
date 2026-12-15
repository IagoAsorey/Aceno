"""OpenCV VideoCapture implementation of FrameSource."""

from __future__ import annotations

import sys
from typing import Any, Optional

import cv2

from src.camera.base import FrameSource
from src.config.schema import CameraConfig
from src.core.types import FrameData

_BACKEND_ATTR_BY_NAME: dict[str, str] = {
    "v4l2": "CAP_V4L2",
    "dshow": "CAP_DSHOW",
    "msmf": "CAP_MSMF",
    "avfoundation": "CAP_AVFOUNDATION",
}

_AUTO_BACKEND_BY_PLATFORM: dict[str, str] = {
    "linux": "v4l2",
    "win32": "dshow",
    "darwin": "avfoundation",
}


def resolve_capture_backend(
    backend: str, platform: str, cv2_module: Any
) -> Optional[int]:
    """Resolves a configured camera backend name to an OpenCV CAP_* constant, if any."""
    name = backend.strip().lower()
    if name == "default":
        return None
    if name == "auto":
        name = _AUTO_BACKEND_BY_PLATFORM.get(platform, "")

    attr = _BACKEND_ATTR_BY_NAME.get(name)
    return getattr(cv2_module, attr, None) if attr else None


class OpenCVCamera(FrameSource):
    """Captures BGR video frames using OpenCV VideoCapture."""

    def __init__(self, camera_cfg: Optional[CameraConfig] = None) -> None:
        self.config: CameraConfig = camera_cfg or CameraConfig()
        self._cap: Optional[cv2.VideoCapture] = None

    def open(self) -> None:
        """Opens the configured OpenCV camera device with cross-platform backend selection."""
        if self._cap is not None:
            self.close()

        cfg = self.config
        cap: Optional[cv2.VideoCapture] = None
        preferred_api = resolve_capture_backend(cfg.backend, sys.platform, cv2)

        if preferred_api is not None:
            cap = cv2.VideoCapture(cfg.index, preferred_api)
            if not cap.isOpened():
                cap.release()
                cap = None

        if cap is None:
            cap = cv2.VideoCapture(cfg.index)

        if not cap.isOpened():
            cap.release()
            raise RuntimeError(f"Could not open video camera (index {cfg.index}).")

        if cfg.fourcc and len(cfg.fourcc) == 4:
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*cfg.fourcc))
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.width)
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.height)
        if cfg.fps > 0:
            cap.set(cv2.CAP_PROP_FPS, cfg.fps)
        if cfg.buffer_size > 0:
            cap.set(cv2.CAP_PROP_BUFFERSIZE, cfg.buffer_size)

        self._cap = cap

    def read(self) -> Optional[FrameData]:
        """Reads the next BGR frame from the camera, returning None on driver failure."""
        if self._cap is None or not self._cap.isOpened():
            return None
        try:
            ret, frame = self._cap.read()
        except Exception:
            return None
        if not ret or frame is None:
            return None
        return FrameData(bgr=frame)

    def close(self) -> None:
        """Releases the OpenCV VideoCapture resource."""
        if self._cap is not None:
            self._cap.release()
            self._cap = None
