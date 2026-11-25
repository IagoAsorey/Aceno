"""Image frame pre-processing pipeline and built-in frame processors."""

from __future__ import annotations

from typing import Callable, Sequence

from src.settings.schema import CameraConfig
from src.core.types import FrameData
from src.processing.base import FrameProcessor

FrameProcessorFactory = Callable[[CameraConfig], FrameProcessor]


class ResizeFrameProcessor(FrameProcessor):
    """Resizes frame.bgr to target dimensions if the camera driver ignored CAP_PROP_FRAME_*."""

    def __init__(self, width: int, height: int) -> None:
        self.width = width
        self.height = height

    def process(self, frame: FrameData) -> FrameData:
        """Resizes frame.bgr in-place replacement only when dimensions differ."""
        import cv2

        bgr = frame.bgr
        if bgr.shape[1] != self.width or bgr.shape[0] != self.height:
            frame.bgr = cv2.resize(bgr, (self.width, self.height))
        return frame


class ConvertBGRToRGBProcessor(FrameProcessor):
    """Converts frame.bgr to RGB and populates frame.rgb for detector backends."""

    def process(self, frame: FrameData) -> FrameData:
        """Populates frame.rgb from frame.bgr using OpenCV."""
        import cv2

        frame.rgb = cv2.cvtColor(frame.bgr, cv2.COLOR_BGR2RGB)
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
                lambda cfg: ResizeFrameProcessor(width=cfg.width, height=cfg.height),
            )
            self.register("bgr_to_rgb", lambda _cfg: ConvertBGRToRGBProcessor())

    def register(self, name: str, factory: FrameProcessorFactory) -> None:
        """Registers a frame processor factory under `name`."""
        self._factories[name] = factory

    def create(self, name: str, camera_cfg: CameraConfig) -> FrameProcessor:
        """Instantiates a registered frame processor by name."""
        factory = self._factories.get(name)
        if factory is None:
            raise ValueError(
                f"Unknown frame processor '{name}'. Available: {sorted(self._factories)}"
            )
        return factory(camera_cfg)


def build_frame_pipeline(
    names: Sequence[str],
    camera_cfg: CameraConfig,
    registry: FrameProcessorRegistry | None = None,
) -> FramePipeline:
    """Builds a FramePipeline from processor names, ensuring BGR->RGB conversion."""
    reg = registry or FrameProcessorRegistry()
    processors = [reg.create(name, camera_cfg) for name in names]
    if not any(isinstance(p, ConvertBGRToRGBProcessor) for p in processors):
        processors.append(reg.create("bgr_to_rgb", camera_cfg))
    return FramePipeline(processors)
