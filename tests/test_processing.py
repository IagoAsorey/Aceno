"""Tests for src.processing (frame_pipeline and landmark_pipeline)."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from src.config.schema import CameraConfig, ProcessingConfig
from src.core.types import FrameData, HandData, Landmark
from src.processing import frame_pipeline as fp
from src.processing import landmark_pipeline as lp
from tests.conftest import FakeClock, FakeImage


def test_build_frame_pipeline_rgb_insertion_ordering() -> None:
    cam_cfg = CameraConfig()

    p1 = fp.build_frame_pipeline(["resize", "auto_gamma", "clahe"], cam_cfg)
    assert [type(p) for p in p1.processors] == [
        fp.ResizeFrameProcessor,
        fp.ConvertBGRToRGBProcessor,
        fp.AutoGammaProcessor,
        fp.CLAHEProcessor,
    ]

    p2 = fp.build_frame_pipeline(["auto_gamma"], cam_cfg)
    assert [type(p) for p in p2.processors] == [
        fp.ConvertBGRToRGBProcessor,
        fp.AutoGammaProcessor,
    ]

    p3 = fp.build_frame_pipeline(["resize", "inference_resize", "auto_gamma"], cam_cfg)
    assert [type(p) for p in p3.processors] == [
        fp.ResizeFrameProcessor,
        fp.InferenceResizeProcessor,
        fp.AutoGammaProcessor,
    ]

    with pytest.raises(ValueError, match="Unknown frame processor"):
        fp.build_frame_pipeline(["nonexistent"], cam_cfg)


def test_frame_processors_runtime_and_optimizations(
    fake_cv2_numpy: SimpleNamespace,
) -> None:
    cv2 = fake_cv2_numpy.cv2

    # ResizeFrameProcessor: shrink -> INTER_AREA, enlarge -> INTER_LINEAR, same -> skipped
    frame = FrameData(bgr=FakeImage((480, 640, 3)))
    fp.ResizeFrameProcessor(320, 240).process(frame)
    assert fake_cv2_numpy.resize_calls[-1] == ((480, 640), (320, 240), cv2.INTER_AREA)

    fp.ResizeFrameProcessor(640, 480).process(frame)
    assert fake_cv2_numpy.resize_calls[-1] == ((240, 320), (640, 480), cv2.INTER_LINEAR)

    prev_count = len(fake_cv2_numpy.resize_calls)
    fp.ResizeFrameProcessor(640, 480).process(frame)
    assert len(fake_cv2_numpy.resize_calls) == prev_count

    # InferenceResizeProcessor preserves full-res frame.bgr while producing resized frame.rgb
    inf_frame = FrameData(bgr=FakeImage((480, 640, 3)))
    fp.InferenceResizeProcessor(320, 240).process(inf_frame)
    assert inf_frame.bgr.shape == (480, 640, 3)
    assert inf_frame.rgb.shape == (240, 320, 3)

    # AutoGammaProcessor: dark frames trigger cached LUT; bright frames skipped; no GRAY copy
    gamma = fp.AutoGammaProcessor()
    fake_cv2_numpy.mean_rgb[:] = [40.0, 40.0, 40.0, 0.0]
    gamma.process(FrameData(bgr=FakeImage(), rgb=FakeImage()))
    gamma.process(FrameData(bgr=FakeImage(), rgb=FakeImage()))
    assert fake_cv2_numpy.lut_calls == 2
    assert len(gamma._lut_cache) == 1

    fake_cv2_numpy.mean_rgb[:] = [160.0, 160.0, 160.0, 0.0]
    bright_rgb = FakeImage(tag="bright")
    bright_frame = FrameData(bgr=FakeImage(), rgb=bright_rgb)
    gamma.process(bright_frame)
    assert bright_frame.rgb is bright_rgb
    assert cv2.COLOR_RGB2GRAY not in fake_cv2_numpy.cvt_calls

    # CLAHEProcessor modifies L channel in-place without split/merge
    clahe = fp.CLAHEProcessor()
    clahe.process(FrameData(bgr=FakeImage(), rgb=FakeImage()))
    assert fake_cv2_numpy.clahe_apply_calls == 1
    assert fake_cv2_numpy.split_calls == 0
    assert fake_cv2_numpy.merge_calls == 0
    assert fake_cv2_numpy.cvt_calls[-2:] == [cv2.COLOR_RGB2LAB, cv2.COLOR_LAB2RGB]


def test_frame_processor_validation_bounds() -> None:
    with pytest.raises(ValueError):
        fp.ResizeFrameProcessor(0, 480)
    with pytest.raises(ValueError):
        fp.InferenceResizeProcessor(320, -1)
    for bad_target in (0.0, -5.0, 255.0, 300.0):
        with pytest.raises(ValueError):
            fp.AutoGammaProcessor(target_luma=bad_target)


def test_landmark_pipeline_one_euro_and_hand_scale(fake_clock: FakeClock) -> None:
    # Registry no longer exposes "ema"
    reg = lp.LandmarkProcessorRegistry()
    with pytest.raises(ValueError, match="Unknown landmark processor"):
        reg.create("ema")

    proc_cfg = ProcessingConfig()
    one_euro = lp.OneEuroLandmarkProcessor(clock=fake_clock)
    assert (one_euro.min_cutoff, one_euro.beta, one_euro.d_cutoff) == (
        proc_cfg.one_euro_min_cutoff,
        proc_cfg.one_euro_beta,
        proc_cfg.one_euro_d_cutoff,
    )

    lms0 = tuple(Landmark(0.5, 0.5, 0.0) for _ in range(21))
    lms1 = tuple(Landmark(0.6, 0.4, 0.05) for _ in range(21))

    out0 = one_euro.process([HandData(label="Right", landmarks=lms0, scale=1.25)])
    assert out0[0].landmarks == lms0 and out0[0].scale == 1.25

    fake_clock.advance(0.033)
    out1 = one_euro.process([HandData(label="Right", landmarks=lms1, scale=1.25)])
    assert 0.5 < out1[0].landmarks[0].x < 0.6
    assert 0.4 < out1[0].landmarks[0].y < 0.5
    assert out1[0].scale == 1.25

    one_euro.reset("Right")
    fake_clock.advance(0.033)
    out2 = one_euro.process([HandData(label="Right", landmarks=lms1, scale=1.5)])
    assert out2[0].landmarks == lms1

    # HandScaleLandmarkProcessor math & bounds
    scaler = lp.HandScaleLandmarkProcessor(
        reference_palm_size=0.2, min_scale=0.5, max_scale=2.0
    )
    lms_scale = [Landmark(0.0, 0.0, 0.0) for _ in range(21)]
    lms_scale[9] = Landmark(0.3, 0.4, 0.0)  # distance 0.5 -> raw 2.5 -> clamped 2.0
    scaled = scaler.process([HandData(label="Left", landmarks=tuple(lms_scale))])
    assert scaled[0].scale == 2.0

    with pytest.raises(ValueError):
        lp.HandScaleLandmarkProcessor(reference_palm_size=0.0)
    with pytest.raises(ValueError):
        lp.HandScaleLandmarkProcessor(min_scale=0.0)
    with pytest.raises(ValueError):
        lp.HandScaleLandmarkProcessor(min_scale=2.0, max_scale=1.0)

    pipeline = lp.build_landmark_pipeline(["one_euro", "hand_scale"], proc_cfg)
    assert len(pipeline.processors) == 2
    pipeline.reset("Right")
