"""Tests for src.detection (base contract, model download, parsing, and MediaPipe backend)."""

from __future__ import annotations

import io
from pathlib import Path
from types import SimpleNamespace
import urllib.request

import pytest

from src.config.schema import DetectorConfig
from src.detection.base import HandDetectorBackend
from src.detection.mediapipe import (
    MediaPipeHandDetector,
    _parse_hand_results,
    ensure_model_file,
)
from tests.conftest import FakeClock


def test_ensure_model_file_behaviors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    existing = tmp_path / "existing.task"
    existing.write_bytes(b"cached-model")

    def fail_network(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Network must not be called for cached model")

    monkeypatch.setattr(urllib.request, "urlopen", fail_network)
    assert ensure_model_file(existing, "https://example.invalid/m.task") == existing

    # Atomic download with timeout and suffixless path support
    seen_calls: list[tuple[str, float | None]] = []

    def ok_urlopen(url: str, timeout: float | None = None) -> io.BytesIO:
        seen_calls.append((url, timeout))
        return io.BytesIO(b"binary-model-payload")

    monkeypatch.setattr(urllib.request, "urlopen", ok_urlopen)
    target = tmp_path / "models" / "hand_landmarker"
    out = ensure_model_file(target, "https://example.invalid/hand.task", timeout=15.0)
    assert out == target
    assert target.read_bytes() == b"binary-model-payload"
    assert seen_calls == [("https://example.invalid/hand.task", 15.0)]
    assert not (tmp_path / "models" / "hand_landmarker.tmp").exists()

    # Empty payload raises RuntimeError and cleans up temp file
    empty_target = tmp_path / "empty.task"
    monkeypatch.setattr(
        urllib.request, "urlopen", lambda _url, timeout=None: io.BytesIO(b"")
    )
    with pytest.raises(RuntimeError, match="empty"):
        ensure_model_file(empty_target, "https://example.invalid/empty.task")
    assert not empty_target.exists()
    assert not (tmp_path / "empty.task.tmp").exists()

    # Network failure cleans up temp file and propagates exception
    err_target = tmp_path / "err.task"

    def raise_err(_url: str, timeout: float | None = None) -> None:
        raise OSError("timeout")

    monkeypatch.setattr(urllib.request, "urlopen", raise_err)
    with pytest.raises(OSError, match="timeout"):
        ensure_model_file(err_target, "https://example.invalid/err.task")
    assert not err_target.exists()
    assert not (tmp_path / "err.task.tmp").exists()


def test_parse_hand_results_edge_cases() -> None:
    assert _parse_hand_results(None) == []
    assert _parse_hand_results(SimpleNamespace(hand_landmarks=[], handedness=[])) == []

    lm_no_z = SimpleNamespace(x=0.1, y=0.2)
    lm_with_z = SimpleNamespace(x=0.3, y=0.4, z=-0.05)
    result = SimpleNamespace(
        hand_landmarks=[
            [lm_no_z],
            [lm_with_z],  # duplicate Right -> skipped
            [lm_with_z],  # empty handedness entry -> skipped safely
            [lm_with_z],  # Left -> kept
            [lm_no_z],    # index beyond handedness length -> skipped safely
        ],
        handedness=[
            [SimpleNamespace(category_name="Right")],
            [SimpleNamespace(category_name="Right")],
            [],
            [SimpleNamespace(category_name="Left")],
        ],
    )

    hands = _parse_hand_results(result)
    assert [h.label for h in hands] == ["Right", "Left"]
    assert hands[0].landmarks[0].z == 0.0
    assert hands[1].landmarks[0].z == -0.05


def test_mediapipe_hand_detector_lifecycle_and_timestamps(
    tmp_path: Path,
    fake_mediapipe: SimpleNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    model_file = tmp_path / "hand_landmarker.task"
    model_file.write_bytes(b"valid-model")

    fake_mediapipe.next_result = SimpleNamespace(
        hand_landmarks=[[SimpleNamespace(x=0.4, y=0.6, z=-0.02)]],
        handedness=[[SimpleNamespace(category_name="Right")]],
    )

    cfg = DetectorConfig(
        model_path=model_file,
        max_num_hands=2,
        min_detection_confidence=0.7,
        min_presence_confidence=0.75,
        min_tracking_confidence=0.8,
    )
    clock = FakeClock(1.0)

    detector = MediaPipeHandDetector(cfg, clock=clock)
    assert isinstance(detector, HandDetectorBackend)
    assert fake_mediapipe.options.num_hands == 2
    assert fake_mediapipe.options.min_hand_detection_confidence == 0.7

    with detector:
        h1 = detector.detect("frame-1")
        # Stalling and backward clock steps still produce strictly increasing timestamp_ms
        clock.set(1.0)
        h2 = detector.detect("frame-2")
        clock.set(0.5)
        h3 = detector.detect("frame-3")

    assert [h.label for h in h1] == ["Right"]
    assert len(h2) == 1 and len(h3) == 1
    assert [ts for _img, ts in fake_mediapipe.timestamps] == [1000, 1001, 1002]
    assert fake_mediapipe.closed == 1

    # Idempotent close
    detector.close()
    assert fake_mediapipe.closed == 1

    # Detecting after close fails explicitly
    with pytest.raises(RuntimeError, match="closed"):
        detector.detect("frame-4")
