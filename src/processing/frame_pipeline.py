"""Image frame pre-processing pipeline and built-in frame processors."""

from __future__ import annotations

import math
from typing import Any, Callable, Optional, Sequence

from src.core.types import FrameData
from src.processing.base import FrameProcessor
from src.config.schema import CameraConfig, ProcessingConfig

FrameProcessorFactory = Callable[[CameraConfig, ProcessingConfig], FrameProcessor]

_cv2_module: Any = None
_np_module: Any = None


def _get_cv2() -> Any:
    """Lazily imports and caches cv2 to avoid per-frame imports and keep module import pure."""
    global _cv2_module
    if _cv2_module is None:
        import cv2

        _cv2_module = cv2
    return _cv2_module


def _get_numpy() -> Any:
    """Lazily imports and caches numpy to keep module import lightweight."""
    global _np_module
    if _np_module is None:
        import numpy as np

        _np_module = np
    return _np_module


def _resize_image(cv2: Any, image: Any, width: int, height: int) -> Any:
    """Resizes `image` only when its dimensions differ from `(width, height)`."""
    cur_h, cur_w = image.shape[:2]
    if cur_w == width and cur_h == height:
        return image
    shrinking = cur_w > width or cur_h > height
    interp = cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR
    return cv2.resize(image, (width, height), interpolation=interp)


class ResizeFrameProcessor(FrameProcessor):
    """Resizes frame.bgr to target dimensions if the camera driver ignored CAP_PROP_FRAME_*."""

    def __init__(self, width: int, height: int) -> None:
        if width <= 0 or height <= 0:
            raise ValueError(f"Resize dimensions must be positive, got ({width}, {height})")
        self.width = width
        self.height = height

    def process(self, frame: FrameData) -> FrameData:
        """Resizes frame.bgr only when dimensions differ."""
        cv2 = _get_cv2()
        frame.bgr = _resize_image(cv2, frame.bgr, self.width, self.height)
        return frame


class InferenceResizeProcessor(FrameProcessor):
    """Creates a downscaled RGB image in frame.rgb for detection while keeping frame.bgr full-res."""

    def __init__(self, width: int = 320, height: int = 240) -> None:
        if width <= 0 or height <= 0:
            raise ValueError(
                f"Inference resize dimensions must be positive, got ({width}, {height})"
            )
        self.width = width
        self.height = height

    def process(self, frame: FrameData) -> FrameData:
        """Downscales frame.bgr and converts to RGB into frame.rgb."""
        cv2 = _get_cv2()
        resized = _resize_image(cv2, frame.bgr, self.width, self.height)
        frame.rgb = cv2.cvtColor(resized, cv2.COLOR_BGR2RGB)
        return frame


class ConvertBGRToRGBProcessor(FrameProcessor):
    """Converts frame.bgr to RGB and populates frame.rgb for detector backends."""

    def process(self, frame: FrameData) -> FrameData:
        """Populates frame.rgb from frame.bgr using OpenCV."""
        cv2 = _get_cv2()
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
        if not 0.0 < target_luma < 255.0:
            raise ValueError(f"target_luma must be in (0, 255), got {target_luma}")
        self.target_luma = target_luma
        self.low_luma_threshold = low_luma_threshold
        self.min_gamma = min_gamma
        self.max_gamma = max_gamma
        self._lut_cache: dict[float, Any] = {}

    def _get_lut(self, gamma: float) -> Any:
        np = _get_numpy()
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
        cv2 = _get_cv2()

        if frame.rgb is None:
            frame.rgb = cv2.cvtColor(frame.bgr, cv2.COLOR_BGR2RGB)

        r_mean, g_mean, b_mean, _ = cv2.mean(frame.rgb)
        mean_luma = 0.299 * r_mean + 0.587 * g_mean + 0.114 * b_mean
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
        cv2 = _get_cv2()

        if frame.rgb is None:
            frame.rgb = cv2.cvtColor(frame.bgr, cv2.COLOR_BGR2RGB)

        if self._clahe is None:
            self._clahe = cv2.createCLAHE(
                clipLimit=self.clip_limit,
                tileGridSize=(self.tile_grid_size, self.tile_grid_size),
            )

        lab = cv2.cvtColor(frame.rgb, cv2.COLOR_RGB2LAB)
        lab[:, :, 0] = self._clahe.apply(lab[:, :, 0])
        frame.rgb = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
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
        # Insert after any leading BGR resize steps so RGB consumers don't get overwritten.
        insert_idx = 0
        while insert_idx < len(processors) and isinstance(
            processors[insert_idx], ResizeFrameProcessor
        ):
            insert_idx += 1
        processors.insert(insert_idx, reg.create("bgr_to_rgb", camera_cfg, proc_cfg))
    return FramePipeline(processors)
