"""Thread-safe MJPEG frame broker and visualizer for the local Web Config UI."""

from __future__ import annotations

import threading
from typing import Any, Callable, Iterator, Optional

from src.core.types import FrameSnapshot
from src.ui.base import BaseVisualizer


class VideoStreamHub:
    """Thread-safe broker broadcasting latest JPEG frames to connected MJPEG clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._latest_jpeg: Optional[bytes] = None
        self._seq: int = 0
        self._client_count: int = 0
        self._closed: bool = False
        self._status: str = "starting"
        self._status_message: str = ""

    @property
    def has_clients(self) -> bool:
        """Returns True while at least one viewer is consuming the stream."""
        with self._lock:
            return self._client_count > 0 and not self._closed

    def set_status(self, status: str, message: str = "") -> None:
        """Updates current camera status and clears stale frames when unavailable."""
        with self._cond:
            self._status = status
            self._status_message = message
            if status != "active":
                self._latest_jpeg = None
            self._cond.notify_all()

    def get_status(self) -> tuple[str, str]:
        """Returns `(camera_status, status_message)`."""
        with self._lock:
            return self._status, self._status_message

    def publish_jpeg(self, jpeg_bytes: bytes) -> None:
        """Stores a newly encoded JPEG frame and wakes waiting stream consumers."""
        with self._cond:
            if self._closed:
                return
            self._status = "active"
            self._status_message = ""
            self._latest_jpeg = jpeg_bytes
            self._seq += 1
            self._cond.notify_all()

    def set_camera_status(self, status: str, message: str = "") -> None:
        """Forwards camera availability status to the shared VideoStreamHub."""
        self.hub.set_status(status, message)

    def close(self) -> None:
        """Marks the hub closed and unblocks all waiting client iterators."""
        with self._cond:
            self._closed = True
            self._cond.notify_all()

    def iter_frames(
        self,
        wait_timeout_sec: float = 0.25,
        stop_check: Optional[Callable[[], bool]] = None,
    ) -> Iterator[bytes]:
        """Yields distinct JPEG frames until closed, stop_check triggers, or the caller exits."""
        with self._cond:
            if self._closed:
                return
            self._client_count += 1

        try:
            last_seq = 0
            while True:
                with self._cond:
                    while not self._closed and (
                        self._latest_jpeg is None or self._seq == last_seq
                    ):
                        if stop_check is not None and stop_check():
                            return
                        self._cond.wait(timeout=wait_timeout_sec)

                    if self._closed:
                        return

                    frame_bytes = self._latest_jpeg
                    if frame_bytes is None or self._seq == last_seq:
                        continue
                    last_seq = self._seq

                yield frame_bytes
        finally:
            with self._cond:
                self._client_count = max(0, self._client_count - 1)


class WebStreamVisualizer(BaseVisualizer):
    """Visualizer that encodes annotated frames to JPEG only when web clients are connected."""

    def __init__(self, hub: VideoStreamHub, jpeg_quality: int = 80) -> None:
        self.hub = hub
        self.jpeg_quality = max(10, min(100, int(jpeg_quality)))
        self._cv2: Any = None
        self._render_frame: Optional[Callable[[FrameSnapshot], Any]] = None

    def _ensure_renderer(self) -> tuple[Any, Callable[[FrameSnapshot], Any]]:
        """Lazily imports and caches OpenCV and the HUD renderer on first stream client."""
        if self._cv2 is None or self._render_frame is None:
            # Deferred import keeps Web UI and CLI usable without OpenCV when not streaming.
            import cv2
            from src.ui.opencv_hud import render_annotated_frame

            self._cv2 = cv2
            self._render_frame = render_annotated_frame
        return self._cv2, self._render_frame

    def render(self, snapshot: FrameSnapshot) -> bool:
        """Renders and publishes the annotated frame when at least one viewer is connected."""
        if not self.hub.has_clients:
            return False

        cv2, render_annotated_frame = self._ensure_renderer()
        annotated = render_annotated_frame(snapshot)
        ok, encoded = cv2.imencode(
            ".jpg",
            annotated,
            [int(cv2.IMWRITE_JPEG_QUALITY), self.jpeg_quality],
        )
        if ok:
            self.hub.publish_jpeg(encoded.tobytes())
        return False

    def set_camera_status(self, status: str, message: str = "") -> None:
        """Forwards camera availability status to the shared VideoStreamHub."""
        self.hub.set_status(status, message)

    def close(self) -> None:
        """Closes the underlying VideoStreamHub on engine shutdown."""
        self.hub.close()
