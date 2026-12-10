"""Shared pytest fixtures and pure-Python mocks for Aceno test suite."""

from __future__ import annotations

import sys
import types
from types import SimpleNamespace
from typing import Any

import pytest

from src.core.types import HandData, Landmark


class FakeClock:
    """Deterministic monotonic clock helper for time-based tests."""

    def __init__(self, start: float = 0.0) -> None:
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, dt: float) -> float:
        self.now += float(dt)
        return self.now

    def set(self, value: float) -> float:
        self.now = float(value)
        return self.now


@pytest.fixture
def fake_clock() -> FakeClock:
    """Provides a deterministic FakeClock starting at t = 0.0."""
    return FakeClock(0.0)


def make_hand(
    label: str = "Right",
    *,
    palm_visible: bool = True,
    wrist_xy: tuple[float, float] = (0.50, 0.80),
    thumb_tip_xy: tuple[float, float] = (0.75, 0.55),
    index_tip_xy: tuple[float, float] = (0.60, 0.25),
    middle_tip_xy: tuple[float, float] = (0.50, 0.70),
    ring_tip_xy: tuple[float, float] = (0.45, 0.70),
    pinky_tip_xy: tuple[float, float] = (0.40, 0.70),
    scale: float = 1.0,
) -> HandData:
    """Builds a synthetic 21-landmark HandData with controllable pose and orientation."""
    lms = [Landmark(0.5, 0.5, 0.0) for _ in range(21)]
    lms[0] = Landmark(wrist_xy[0], wrist_xy[1], 0.0)

    is_right_palm = (label == "Right") if palm_visible else (label != "Right")
    if is_right_palm:
        lms[5] = Landmark(0.58, 0.50, 0.0)
        lms[17] = Landmark(0.42, 0.50, 0.0)
    else:
        lms[5] = Landmark(0.42, 0.50, 0.0)
        lms[17] = Landmark(0.58, 0.50, 0.0)

    # Thumb IP positioned so default Right/Left extension checks behave intuitively.
    lms[3] = Landmark(0.68 if label == "Right" else 0.32, 0.55, 0.0)

    # MCP base knuckles at y = 0.50; PIPs at y = 0.42 (finger is extended when tip.y < mcp.y).
    lms[9] = Landmark(0.50, 0.50, 0.0)
    lms[13] = Landmark(0.45, 0.50, 0.0)
    for pip_idx, x_val in ((6, 0.58), (10, 0.50), (14, 0.45), (18, 0.40)):
        lms[pip_idx] = Landmark(x_val, 0.42, 0.0)

    lms[4] = Landmark(thumb_tip_xy[0], thumb_tip_xy[1], 0.0)
    lms[8] = Landmark(index_tip_xy[0], index_tip_xy[1], 0.0)
    lms[12] = Landmark(middle_tip_xy[0], middle_tip_xy[1], 0.0)
    lms[16] = Landmark(ring_tip_xy[0], ring_tip_xy[1], 0.0)
    lms[20] = Landmark(pinky_tip_xy[0], pinky_tip_xy[1], 0.0)
    return HandData(label=label, landmarks=tuple(lms), scale=scale)


class FakeImage:
    """Minimal 3-channel image stub supporting .shape, .copy(), and lab[:, :, 0] mutation."""

    def __init__(self, shape: tuple[int, int, int] = (240, 320, 3), tag: str = "img") -> None:
        self.shape = shape
        self.tag = tag
        self.l_channel: list[int] = [10, 20, 30]
        self.bytes_payload = b"fake-jpeg-bytes"

    def copy(self) -> FakeImage:
        copied = FakeImage(self.shape, self.tag)
        copied.l_channel = list(self.l_channel)
        return copied

    def tobytes(self) -> bytes:
        return self.bytes_payload

    def __getitem__(self, key: Any) -> Any:
        if key == (slice(None), slice(None), 0):
            return self.l_channel
        raise KeyError(key)

    def __setitem__(self, key: Any, value: Any) -> None:
        if key == (slice(None), slice(None), 0):
            self.l_channel = list(value)
        else:
            raise KeyError(key)


@pytest.fixture
def fake_cv2_numpy(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Injects pure-Python cv2 and numpy stubs into sys.modules without touching system libs."""
    import src.processing.frame_pipeline as fp

    state = SimpleNamespace(
        resize_calls=[],
        cvt_calls=[],
        mean_rgb=[50.0, 50.0, 50.0, 0.0],
        lut_calls=0,
        split_calls=0,
        merge_calls=0,
        clahe_apply_calls=0,
        line_calls=0,
        circle_calls=0,
        flip_calls=0,
        texts=[],
        imencode_ok=True,
        imencode_calls=[],
    )

    class _FakeCLAHE:
        def apply(self, channel: list[int]) -> list[int]:
            state.clahe_apply_calls += 1
            return [v + 1 for v in channel]

    fake_cv2 = types.ModuleType("cv2")
    fake_cv2.INTER_AREA = 3
    fake_cv2.INTER_LINEAR = 1
    fake_cv2.COLOR_BGR2RGB = 4
    fake_cv2.COLOR_RGB2LAB = 44
    fake_cv2.COLOR_LAB2RGB = 56
    fake_cv2.COLOR_RGB2GRAY = 7
    fake_cv2.FONT_HERSHEY_SIMPLEX = 0
    fake_cv2.LINE_AA = 16
    fake_cv2.IMWRITE_JPEG_QUALITY = 1
    fake_cv2.CAP_V4L2 = 200
    fake_cv2.CAP_DSHOW = 700
    fake_cv2.CAP_MSMF = 1400
    fake_cv2.CAP_AVFOUNDATION = 1200
    fake_cv2.CAP_PROP_FOURCC = 6
    fake_cv2.CAP_PROP_FRAME_WIDTH = 3
    fake_cv2.CAP_PROP_FRAME_HEIGHT = 4
    fake_cv2.CAP_PROP_FPS = 5
    fake_cv2.CAP_PROP_BUFFERSIZE = 38

    fake_cv2.resize = lambda img, size, interpolation=None: (
        state.resize_calls.append((img.shape[:2], size, interpolation))
        or FakeImage((size[1], size[0], 3), "resized")
    )
    fake_cv2.cvtColor = lambda img, code: (
        state.cvt_calls.append(code) or FakeImage(img.shape, f"cvt_{code}")
    )
    fake_cv2.mean = lambda _img: tuple(state.mean_rgb)
    fake_cv2.LUT = lambda img, _lut: (
        setattr(state, "lut_calls", state.lut_calls + 1)
        or FakeImage(img.shape, "lut")
    )
    fake_cv2.createCLAHE = lambda clipLimit, tileGridSize: _FakeCLAHE()
    fake_cv2.split = lambda _img: setattr(state, "split_calls", state.split_calls + 1)
    fake_cv2.merge = lambda _chans: setattr(state, "merge_calls", state.merge_calls + 1)
    fake_cv2.line = lambda *_a, **_kw: setattr(state, "line_calls", state.line_calls + 1)
    fake_cv2.circle = lambda *_a, **_kw: setattr(
        state, "circle_calls", state.circle_calls + 1
    )
    fake_cv2.flip = lambda img, _code: (
        setattr(state, "flip_calls", state.flip_calls + 1) or img
    )
    fake_cv2.putText = lambda _img, text, *_a, **_kw: state.texts.append(text)
    fake_cv2.imencode = lambda ext, img, params: (
        state.imencode_calls.append((ext, img, params))
        or (state.imencode_ok, FakeImage(tag="jpeg"))
    )
    fake_cv2.VideoWriter_fourcc = lambda *chars: sum(ord(c) << (8 * i) for i, c in enumerate(chars))
    fake_cv2.VideoCapture = None

    fake_np = types.ModuleType("numpy")
    fake_np.uint8 = int
    fake_np.ndarray = object
    fake_np.array = lambda data, dtype=None: list(data)

    monkeypatch.setitem(sys.modules, "cv2", fake_cv2)
    monkeypatch.setitem(sys.modules, "numpy", fake_np)
    monkeypatch.setattr(fp, "_cv2_module", None)
    monkeypatch.setattr(fp, "_np_module", None)

    state.cv2 = fake_cv2
    state.numpy = fake_np
    return state


@pytest.fixture
def fake_mediapipe(monkeypatch: pytest.MonkeyPatch) -> SimpleNamespace:
    """Injects stub mediapipe package tree into sys.modules."""
    state = SimpleNamespace(
        options=None,
        timestamps=[],
        closed=0,
        next_result=SimpleNamespace(hand_landmarks=[], handedness=[]),
    )

    class _FakeLandmarker:
        def detect_for_video(self, mp_image: Any, timestamp_ms: int) -> Any:
            state.timestamps.append((mp_image, timestamp_ms))
            return state.next_result

        def close(self) -> None:
            state.closed += 1

    fake_mp = types.ModuleType("mediapipe")
    fake_mp.ImageFormat = SimpleNamespace(SRGB="SRGB")
    fake_mp.Image = lambda image_format, data: SimpleNamespace(
        format=image_format, data=data
    )

    fake_tasks = types.ModuleType("mediapipe.tasks")
    fake_mp_python = types.ModuleType("mediapipe.tasks.python")
    fake_mp_python.BaseOptions = lambda model_asset_path: SimpleNamespace(
        model_asset_path=model_asset_path
    )
    fake_vision = types.ModuleType("mediapipe.tasks.python.vision")
    fake_vision.RunningMode = SimpleNamespace(VIDEO="VIDEO")
    fake_vision.HandLandmarkerOptions = lambda **kw: SimpleNamespace(**kw)
    fake_vision.HandLandmarker = SimpleNamespace(
        create_from_options=lambda opts: (
            setattr(state, "options", opts) or _FakeLandmarker()
        )
    )

    fake_mp.tasks = fake_tasks
    fake_tasks.python = fake_mp_python
    fake_mp_python.vision = fake_vision

    monkeypatch.setitem(sys.modules, "mediapipe", fake_mp)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks", fake_tasks)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python", fake_mp_python)
    monkeypatch.setitem(sys.modules, "mediapipe.tasks.python.vision", fake_vision)
    return state
