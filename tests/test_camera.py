"""Tests for src.camera (base contract, backend resolution, and OpenCVCamera)."""

from __future__ import annotations

import importlib
import sys
from types import SimpleNamespace
from typing import Any

import pytest

from src.camera.base import FrameSource
from src.config.schema import CameraConfig


def _load_camera_module(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.delitem(sys.modules, "src.camera.opencv", raising=False)
    return importlib.import_module("src.camera.opencv")


def test_resolve_capture_backend_cross_platform(fake_cv2_numpy: SimpleNamespace, monkeypatch: pytest.MonkeyPatch) -> None:
    cam_mod = _load_camera_module(monkeypatch)
    cv2 = fake_cv2_numpy.cv2

    assert cam_mod.resolve_capture_backend("auto", "linux", cv2) == cv2.CAP_V4L2
    assert cam_mod.resolve_capture_backend("auto", "win32", cv2) == cv2.CAP_DSHOW
    assert cam_mod.resolve_capture_backend("auto", "darwin", cv2) == cv2.CAP_AVFOUNDATION
    assert cam_mod.resolve_capture_backend("auto", "freebsd", cv2) is None
    assert cam_mod.resolve_capture_backend("DEFAULT", "linux", cv2) is None
    assert cam_mod.resolve_capture_backend(" msmf ", "win32", cv2) == cv2.CAP_MSMF

    # Missing attribute on cv2 falls back gracefully to None
    assert cam_mod.resolve_capture_backend("v4l2", "linux", SimpleNamespace()) is None


def test_open_cv_camera_lifecycle_and_fallback(
    fake_cv2_numpy: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    cam_mod = _load_camera_module(monkeypatch)
    cv2 = fake_cv2_numpy.cv2

    created_caps: list[Any] = []

    class FakeCapture:
        def __init__(self, index: int, api: int | None = None, opened: bool = True) -> None:
            self.index = index
            self.api = api
            self._opened = opened
            self.props: list[tuple[int, Any]] = []
            self.released = False
            self.reads: list[tuple[bool, Any]] = [(True, "frame-1"), (True, None), (False, "x")]
            created_caps.append(self)

        def isOpened(self) -> bool:
            return self._opened

        def set(self, prop: int, value: Any) -> None:
            self.props.append((prop, value))

        def read(self) -> tuple[bool, Any]:
            return self.reads.pop(0) if self.reads else (False, None)

        def release(self) -> None:
            self.released = True

    def fake_video_capture(index: int, api: int | None = None) -> FakeCapture:
        # Simulate preferred V4L2 API failing first, then default fallback succeeding
        if api == cv2.CAP_V4L2:
            return FakeCapture(index, api, opened=False)
        return FakeCapture(index, api, opened=True)

    monkeypatch.setattr(cv2, "VideoCapture", fake_video_capture)
    monkeypatch.setattr(cam_mod.sys, "platform", "linux")

    cfg = CameraConfig(index=1, width=1280, height=720, fps=60, fourcc="MJPG", buffer_size=2, backend="auto")
    cam = cam_mod.OpenCVCamera(cfg)
    assert isinstance(cam, FrameSource)

    # Reading before open() returns None
    assert cam.read() is None

    with cam:
        assert len(created_caps) == 2
        assert created_caps[0].released is True  # failed V4L2 cap released
        active_cap = created_caps[1]
        assert active_cap.api is None
        assert (cv2.CAP_PROP_FRAME_WIDTH, 1280) in active_cap.props
        assert (cv2.CAP_PROP_FRAME_HEIGHT, 720) in active_cap.props
        assert (cv2.CAP_PROP_FPS, 60) in active_cap.props
        assert (cv2.CAP_PROP_BUFFERSIZE, 2) in active_cap.props

        f1 = cam.read()
        assert f1 is not None and f1.bgr == "frame-1"
        assert cam.read() is None  # frame is None guard
        assert cam.read() is None  # ret is False

    assert active_cap.released is True
    # Idempotent close
    cam.close()


def test_open_cv_camera_double_open_and_unopenable_raises(
    fake_cv2_numpy: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    cam_mod = _load_camera_module(monkeypatch)
    cv2 = fake_cv2_numpy.cv2
    caps: list[Any] = []

    class FakeCapture:
        def __init__(self, is_open: bool = True) -> None:
            self._open = is_open
            self.released = False
            caps.append(self)

        def isOpened(self) -> bool:
            return self._open

        def set(self, *_args: Any) -> None:
            return None

        def read(self) -> tuple[bool, Any]:
            return False, None

        def release(self) -> None:
            self.released = True

    monkeypatch.setattr(cv2, "VideoCapture", lambda *_a: FakeCapture(is_open=True))
    cam = cam_mod.OpenCVCamera(CameraConfig(backend="default"))
    cam.open()
    first_cap = caps[0]
    cam.open()
    assert first_cap.released is True
    cam.close()

    monkeypatch.setattr(cv2, "VideoCapture", lambda *_a: FakeCapture(is_open=False))
    with pytest.raises(RuntimeError, match="Could not open video camera"):
        cam_mod.OpenCVCamera(CameraConfig(index=3, backend="default")).open()


def test_open_cv_camera_read_returns_none_on_closed_or_driver_error(
    fake_cv2_numpy: SimpleNamespace, monkeypatch: pytest.MonkeyPatch
) -> None:
    cam_mod = _load_camera_module(monkeypatch)
    cv2 = fake_cv2_numpy.cv2

    class FlakyCapture:
        def __init__(self) -> None:
            self.opened = True
            self.raise_on_read = False
            self.released = False

        def isOpened(self) -> bool:
            return self.opened

        def set(self, *_args: Any) -> None:
            return None

        def read(self) -> tuple[bool, Any]:
            if self.raise_on_read:
                raise RuntimeError("device removed")
            return True, "frame-ok"

        def release(self) -> None:
            self.released = True
            self.opened = False

    cap = FlakyCapture()
    monkeypatch.setattr(cv2, "VideoCapture", lambda *_a: cap)
    cam = cam_mod.OpenCVCamera(CameraConfig(backend="default"))
    cam.open()
    assert cam.read() is not None

    cap.raise_on_read = True
    assert cam.read() is None

    cap.raise_on_read = False
    cap.opened = False
    assert cam.read() is None

    cam.close()
    assert cap.released is True
