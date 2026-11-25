"""Landmark post-processing pipeline, filters, and processor registry."""

from __future__ import annotations

from dataclasses import dataclass
import math
import time
from typing import Callable, Optional, Sequence

from src.core.types import HandData, Landmark
from src.processing.base import LandmarkProcessor
from src.settings.schema import ProcessingConfig

LandmarkProcessorFactory = Callable[[ProcessingConfig], LandmarkProcessor]


@dataclass(slots=True)
class _ScalarOneEuro:
    """1D One-Euro low-pass filter with adaptive cutoff based on speed."""

    x_prev: float
    dx_prev: float = 0.0

    @staticmethod
    def _alpha(cutoff: float, dt: float) -> float:
        tau = 1.0 / (2.0 * math.pi * max(cutoff, 1e-6))
        return 1.0 / (1.0 + tau / dt)

    def step(
        self,
        x: float,
        dt: float,
        min_cutoff: float,
        beta: float,
        d_cutoff: float,
    ) -> float:
        """Filters a single scalar sample `x` over time step `dt`."""
        dx = (x - self.x_prev) / dt
        alpha_d = self._alpha(d_cutoff, dt)
        dx_hat = alpha_d * dx + (1.0 - alpha_d) * self.dx_prev

        cutoff = min_cutoff + beta * abs(dx_hat)
        alpha = self._alpha(cutoff, dt)
        x_hat = alpha * x + (1.0 - alpha) * self.x_prev

        self.x_prev = x_hat
        self.dx_prev = dx_hat
        return x_hat


@dataclass(slots=True)
class _HandOneEuroState:
    """Stores 3D One-Euro filters for each landmark of a hand."""

    last_ts: float
    filters: list[tuple[_ScalarOneEuro, _ScalarOneEuro, _ScalarOneEuro]]


class OneEuroLandmarkProcessor(LandmarkProcessor):
    """Smooths landmark jitter using an adaptive One-Euro filter per hand."""

    def __init__(
        self,
        min_cutoff: float = 1.5,
        beta: float = 0.05,
        d_cutoff: float = 1.0,
    ) -> None:
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self._states: dict[str, _HandOneEuroState] = {}

    def reset(self, hand_label: str) -> None:
        """Clears filter history when a hand leaves the frame."""
        self._states.pop(hand_label, None)

    def process(self, hands: list[HandData]) -> list[HandData]:
        """Applies One-Euro smoothing to every landmark coordinate per hand."""
        now = time.monotonic()
        output: list[HandData] = []

        for hand in hands:
            if not hand.landmarks:
                output.append(hand)
                continue

            state = self._states.get(hand.label)
            if state is None or len(state.filters) != len(hand.landmarks):
                filters = [
                    (
                        _ScalarOneEuro(lm.x),
                        _ScalarOneEuro(lm.y),
                        _ScalarOneEuro(lm.z),
                    )
                    for lm in hand.landmarks
                ]
                self._states[hand.label] = _HandOneEuroState(last_ts=now, filters=filters)
                output.append(hand)
                continue

            dt = max(now - state.last_ts, 1e-3)
            state.last_ts = now
            smoothed = tuple(
                Landmark(
                    x=fx.step(lm.x, dt, self.min_cutoff, self.beta, self.d_cutoff),
                    y=fy.step(lm.y, dt, self.min_cutoff, self.beta, self.d_cutoff),
                    z=fz.step(lm.z, dt, self.min_cutoff, self.beta, self.d_cutoff),
                )
                for lm, (fx, fy, fz) in zip(hand.landmarks, state.filters)
            )
            output.append(
                HandData(
                    label=hand.label,
                    landmarks=smoothed,
                    wrist_y=smoothed[0].y,
                    scale=hand.scale,
                )
            )

        return output


class EMALandmarkProcessor(LandmarkProcessor):
    """Smooths landmark coordinates using an exponential moving average (EMA)."""

    def __init__(self, alpha: float = 0.45) -> None:
        if not 0.0 < alpha <= 1.0:
            raise ValueError(f"EMA alpha must be in (0, 1], got {alpha}")
        self.alpha = alpha
        self._prev: dict[str, tuple[Landmark, ...]] = {}

    def reset(self, hand_label: str) -> None:
        """Clears EMA history when a hand leaves the frame."""
        self._prev.pop(hand_label, None)

    def process(self, hands: list[HandData]) -> list[HandData]:
        """Applies EMA smoothing to every landmark coordinate per hand."""
        output: list[HandData] = []
        a = self.alpha
        inv = 1.0 - a

        for hand in hands:
            if not hand.landmarks:
                output.append(hand)
                continue

            prev_lms = self._prev.get(hand.label)
            if prev_lms is None or len(prev_lms) != len(hand.landmarks):
                self._prev[hand.label] = hand.landmarks
                output.append(hand)
                continue

            smoothed = tuple(
                Landmark(
                    x=a * cur.x + inv * old.x,
                    y=a * cur.y + inv * old.y,
                    z=a * cur.z + inv * old.z,
                )
                for cur, old in zip(hand.landmarks, prev_lms)
            )
            self._prev[hand.label] = smoothed
            output.append(
                HandData(
                    label=hand.label,
                    landmarks=smoothed,
                    wrist_y=smoothed[0].y,
                    scale=hand.scale,
                )
            )

        return output


class HandScaleLandmarkProcessor(LandmarkProcessor):
    """Computes normalized hand scale (wrist-to-middle-MCP distance) for distance-invariant thresholds."""

    _WRIST = 0
    _MIDDLE_MCP = 9

    def __init__(
        self,
        reference_palm_size: float = 0.18,
        min_scale: float = 0.4,
        max_scale: float = 2.5,
    ) -> None:
        self.reference_palm_size = reference_palm_size
        self.min_scale = min_scale
        self.max_scale = max_scale

    def process(self, hands: list[HandData]) -> list[HandData]:
        """Updates `hand.scale` based on apparent palm size without altering landmark coordinates."""
        output: list[HandData] = []
        for hand in hands:
            scale = hand.scale
            if len(hand.landmarks) > self._MIDDLE_MCP:
                wrist = hand.landmarks[self._WRIST]
                middle_mcp = hand.landmarks[self._MIDDLE_MCP]
                palm_size = math.hypot(middle_mcp.x - wrist.x, middle_mcp.y - wrist.y)
                if palm_size > 1e-6:
                    raw_scale = palm_size / self.reference_palm_size
                    scale = max(self.min_scale, min(self.max_scale, raw_scale))
            output.append(
                HandData(
                    label=hand.label,
                    landmarks=hand.landmarks,
                    wrist_y=hand.wrist_y,
                    scale=scale,
                )
            )
        return output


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

    def __init__(self, register_defaults: bool = True) -> None:
        self._factories: dict[str, LandmarkProcessorFactory] = {}
        if register_defaults:
            self.register(
                "one_euro",
                lambda cfg: OneEuroLandmarkProcessor(
                    min_cutoff=cfg.one_euro_min_cutoff,
                    beta=cfg.one_euro_beta,
                    d_cutoff=cfg.one_euro_d_cutoff,
                ),
            )
            self.register(
                "ema",
                lambda cfg: EMALandmarkProcessor(alpha=cfg.ema_alpha),
            )
            self.register(
                "hand_scale",
                lambda cfg: HandScaleLandmarkProcessor(
                    reference_palm_size=cfg.reference_palm_size,
                    min_scale=cfg.min_hand_scale,
                    max_scale=cfg.max_hand_scale,
                ),
            )

    def register(self, name: str, factory: LandmarkProcessorFactory) -> None:
        """Registers a landmark post-processor factory under `name`."""
        self._factories[name] = factory

    def create(
        self, name: str, processing_cfg: Optional[ProcessingConfig] = None
    ) -> LandmarkProcessor:
        """Instantiates a registered landmark post-processor by name."""
        factory = self._factories.get(name)
        if factory is None:
            raise ValueError(
                f"Unknown landmark processor '{name}'. Available: {sorted(self._factories)}"
            )
        return factory(processing_cfg or ProcessingConfig())


def build_landmark_pipeline(
    names: Sequence[str],
    processing_cfg: Optional[ProcessingConfig] = None,
    registry: Optional[LandmarkProcessorRegistry] = None,
) -> LandmarkPipeline:
    """Builds a LandmarkPipeline from configured processor names."""
    reg = registry or LandmarkProcessorRegistry()
    proc_cfg = processing_cfg or ProcessingConfig()
    processors = [reg.create(name, proc_cfg) for name in names]
    return LandmarkPipeline(processors)
