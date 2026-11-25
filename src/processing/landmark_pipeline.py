"""Landmark post-processing pipeline and processor registry."""

from __future__ import annotations

from typing import Callable, Sequence

from src.core.types import HandData
from src.processing.base import LandmarkProcessor

LandmarkProcessorFactory = Callable[[], LandmarkProcessor]


class LandmarkPipeline:
    """Executes an ordered sequence of LandmarkProcessor filters on detected hands."""

    def __init__(self, processors: Sequence[LandmarkProcessor] = ()) -> None:
        self.processors: list[LandmarkProcessor] = list(processors)

    def process(self, hands: list[HandData]) -> list[HandData]:
        """Applies all registered landmark post-processors sequentially."""
        for processor in self.processors:
            hands = processor.process(hands)
        return hands

    def reset(self, hand_label: str) -> None:
        """Notifies all stateful landmark processors that a hand left the frame."""
        for processor in self.processors:
            processor.reset(hand_label)


class LandmarkProcessorRegistry:
    """Registry mapping configured landmark post-processor names to factories."""

    def __init__(self) -> None:
        self._factories: dict[str, LandmarkProcessorFactory] = {}

    def register(self, name: str, factory: LandmarkProcessorFactory) -> None:
        """Registers a landmark post-processor factory under `name`."""
        self._factories[name] = factory

    def create(self, name: str) -> LandmarkProcessor:
        """Instantiates a registered landmark post-processor by name."""
        factory = self._factories.get(name)
        if factory is None:
            raise ValueError(
                f"Unknown landmark processor '{name}'. Available: {sorted(self._factories)}"
            )
        return factory()


def build_landmark_pipeline(
    names: Sequence[str],
    registry: LandmarkProcessorRegistry | None = None,
) -> LandmarkPipeline:
    """Builds a LandmarkPipeline from configured processor names."""
    reg = registry or LandmarkProcessorRegistry()
    processors = [reg.create(name) for name in names]
    return LandmarkPipeline(processors)
