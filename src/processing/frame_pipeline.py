"""Image frame pre-processing pipeline and built-in frame processors."""

from __future__ import annotations

import math
from typing import Any, Callable, Optional, Sequence

from src.core.types import FrameData
from src.processing.base import FrameProcessor
from src.settings.schema import CameraConfig, ProcessingConfig

FrameProcessorFactory = Callable[[CameraConfig, ProcessingConfig], FrameProcessor]


class ResizeFrameProcessor(FrameProcessor):
    """Resizes frame.bgr to target dimensions if the camera driver ignored CAP_PROP_FRAME_*."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height

    def process(self, frame: FrameData) -> FrameData:
        """Resizes frame.bgr only when dimensions differ."""
        import cv2

        bgr = frame.bgr
        if bgr.shape[1] != self.width or bgr.shape[0] != self.height:
            shrinking = bgr.shape[1] > self.width or bgr.shape[0] > self.height
            interp = cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR
            frame.bgr = cv2.resize(bgr, (self.width, self.height), interpolation=interp)
        return frame


class InferenceResizeProcessor(FrameProcessor):
    """Creates a downscaled RGB image in frame.rgb for detection while keeping frame.bgr full-res."""

    def __init__(self, width: int = 320, height: int = 240) -> None:
        self.width = width
        self.height = height

    def process(self, frame: FrameData) -> FrameData:
        """Downscales frame.bgr and converts to RGB into frame.rgb."""
        import cv2

        bgr = frame.bgr
        if bgr.shape[1] != self.width or bgr.shape[0] != self.height:
            shrinking = bgr.shape[1] > self.width or bgr.shape[0] > self.height
            interp = cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR
            resized = cv2.resize(bgr, (self.width, self.height), interpolation=interp)
        else:
            resized = bgr
        frame.rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        return frame


class ConvertBGRToRGBProcessor(FrameProcessor):
    """Converts frame.bgr to RGB and populates frame.rgb for detector backends."""

    def process(self, frame: FrameData) -> FrameData:
        """Populates frame.rgb from frame.bgr using OpenCV."""
        import cv2

        frame.rgb = cv2.cvtColor(frame.bgr, cv2.COLOR_BGR2RGB)
        return frame


class AutoGammaProcessor(FrameProcessor):
    """Adaptively brightens dark frames in frame.rgb while skipping well-lit frames."""

    def __init__(
        self,
        target_luma: float = 115.0,
        low_luma_threshold: float = 85.0,
        min_gamma: float = 0.45,
        max_gamma: float = 1.0,
    ) -> None:
        self.target_luma = target_luma
        self.low_luma_threshold = low_luma_threshold
        self.min_gamma = min_gamma
        self.max_gamma = max_gamma
        self._lut_cache: dict[float, Any] = {}

    def _get_lut(self, gamma: float) -> Any:
        import numpy as np

        key = round(gamma, 2)
        lut = self._lut_cache.get(key)
        if lut is None:
            table = np.array(
                [min(255, int(((i / 255.0) ** key) * 255.0 + 0.5)) for i in range(256)],
                dtype=np.uint8,
            )
            self._lut_cache[key] = table
            lut = table
        return lut

    def process(self, frame: FrameData) -> FrameData:
        """Applies adaptive gamma correction to frame.rgb only when mean luminance is low."""
        import cv2

        if frame.rgb is None:
            frame.rgb = cv2.cvtColor(frame.bgr, cv2.COLOR_BGR2RGB)

        mean_luma = float(cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2GRAY).mean())
        if mean_luma >= self.low_luma_threshold or mean_luma <= 1.0:
            return frame

        raw_gamma = math.log(self.target_luma / 255.0) / math.log(mean_luma / 255.0)
        gamma = max(self.min_gamma, min(self.max_gamma, raw_gamma))
        frame.rgb = cv2.LUT(frame.rgb, self._get_lut(gamma))
        return frame


class CLAHEProcessor(FrameProcessor):
    """Enhances local contrast on the L channel (LAB color space) without distorting colors."""

    def __init__(self, clip_limit: float = 2.0, tile_grid_size: int = 8) -> None:
        self.clip_limit = clip_limit
        self.tile_grid_size = tile_grid_size
        self._clahe: Any = None

    def process(self, frame: FrameData) -> FrameData:
        """Applies CLAHE to the luminance channel of frame.rgb."""
        import cv2

        if frame.rgb is None:
            frame.rgb = cv2.cvtColor(frame.bgr, cv2.COLOR_BGR2RGB)

        if self._clahe is None:
            self._clahe = cv2.createCLAHE(
                clipLimit=self.clip_limit,
                tileGridSize=(self.tile_grid_size, self.tile_grid_size),
            )

        lab = cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2LAB)
        l_chan, a_chan, b_chan = cv2.split(lab)
        l_eq = self._clahe.apply(l_chan)
        merged = cv2.merge((l_eq, a_chan, b_chan))
        frame.rgb = cv2.cvtColor(merged, cv2.COLOR_LAB2RGB)
        return frame


class FramePipeline:
    """Executes an ordered sequence of FrameProcessor instances."""

    def __init__(self, processors: Sequence[FrameProcessor] = ()) -> None:
        self.processors: list[FrameProcessor] = list(processors)

    def process(self, frame: FrameData) -> FrameData:
        """Runs every configured processor on the incoming FrameData."""
        for processor in self.processors:
            frame = processor.process(frame)
        return frame


class FrameProcessorRegistry:
    """Registry mapping configured frame processor names to factories."""

    def __init__(self, register_defaults: bool = True) -> None:
        self._factories: dict[str, FrameProcessorFactory] = {}
        if register_defaults:
            self.register(
                "resize",
                lambda cam_cfg, _proc_cfg: ResizeFrameProcessor(
                    width=cam_cfg.width, height=cam_cfg.height
                ),
            )
            self.register(
                "inference_resize",
                lambda _cam_cfg, proc_cfg: InferenceResizeProcessor(
                    width=proc_cfg.inference_width, height=proc_cfg.inference_height
                ),
            )
            self.register("bgr_to_rgb", lambda _cam_cfg, _proc_cfg: ConvertBGRToRGBProcessor())
            self.register(
                "auto_gamma",
                lambda _cam_cfg, proc_cfg: AutoGammaProcessor(
                    target_luma=proc_cfg.auto_gamma_target_luma,
                    low_luma_threshold=proc_cfg.auto_gamma_low_luma_threshold,
                    min_gamma=proc_cfg.auto_gamma_min,
                    max_gamma=proc_cfg.auto_gamma_max,
                ),
            )
            self.register(
                "clahe",
                lambda _cam_cfg, proc_cfg: CLAHEProcessor(
                    clip_limit=proc_cfg.clahe_clip_limit,
                    tile_grid_size=proc_cfg.clahe_tile_grid_size,
                ),
            )

    def register(self, name: str, factory: FrameProcessorFactory) -> None:
        """Registers a frame processor factory under `name`."""
        self._factories[name] = factory

    def create(
        self,
        name: str,
        camera_cfg: CameraConfig,
        processing_cfg: Optional[ProcessingConfig] = None,
    ) -> FrameProcessor:
        """Instantiates a registered frame processor by name."""
        factory = self._factories.get(name)
        if factory is None:
            raise ValueError(
                f"Unknown frame processor '{name}'. Available: {sorted(self._factories)}"
            )
        return factory(camera_cfg, processing_cfg or ProcessingConfig())


def build_frame_pipeline(
    names: Sequence[str],
    camera_cfg: CameraConfig,
    processing_cfg: Optional[ProcessingConfig] = None,
    registry: Optional[FrameProcessorRegistry] = None,
) -> FramePipeline:
    """Builds a FramePipeline from processor names, ensuring frame.rgb is populated."""
    reg = registry or FrameProcessorRegistry()
    proc_cfg = processing_cfg or ProcessingConfig()
    processors = [reg.create(name, camera_cfg, proc_cfg) for name in names]
    has_rgb_converter = any(
        isinstance(p, (ConvertBGRToRGBProcessor, InferenceResizeProcessor))
        for p in processors
    )
    if not has_rgb_converter:
        processors.append(reg.create("bgr_to_rgb", camera_cfg, proc_cfg))
    return FramePipeline(processors)
