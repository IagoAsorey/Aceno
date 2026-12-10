"""Windows 11 / 10 display brightness actions."""

from __future__ import annotations

import sys
import threading
from typing import TYPE_CHECKING, Callable, Optional

from src.actions.base import ActionStepSpec, AxisAction, BaseAction

if TYPE_CHECKING:
    from src.config.schema import ActionConfig

_WARNED: set[str] = set()


def _warn_once(key: str, message: str) -> None:
    if key in _WARNED:
        return
    _WARNED.add(key)
    print(f"Warning: {message}", file=sys.stderr)


def _adjust_brightness(delta_percent: int) -> None:
    """Adjusts Windows display brightness via screen-brightness-control (WMI / DDC/CI)."""
    if sys.platform != "win32":
        return

    try:
        import screen_brightness_control as sbc
    except Exception:
        _warn_once(
            "windows-sbc-missing",
            "Package 'screen-brightness-control' not installed; brightness action skipped.",
        )
        return

    delta_spec = f"+{delta_percent}" if delta_percent >= 0 else f"{delta_percent}"
    try:
        sbc.set_brightness(delta_spec)
    except Exception:
        _warn_once(
            "windows-brightness-unsupported",
            "Display brightness control is not supported on the active monitor(s).",
        )


class _BrightnessStepAction(BaseAction):
    """Single-direction Windows brightness step action (non-blocking)."""

    def __init__(
        self,
        delta_percent: int,
        label: str,
        *,
        adjuster: Optional[Callable[[int], None]] = None,
        run_async: bool = True,
    ) -> None:
        self.delta_percent = delta_percent
        self.label = label
        self._adjuster = adjuster
        self._run_async = run_async

    def execute(self) -> str:
        adjuster = self._adjuster or _adjust_brightness
        if self._run_async:
            threading.Thread(
                target=adjuster,
                args=(self.delta_percent,),
                daemon=True,
            ).start()
        else:
            adjuster(self.delta_percent)
        return self.label


class BrightnessAction(AxisAction):
    """Adjusts Windows display brightness via WMI / DDC/CI (`screen-brightness-control`)."""

    def __init__(
        self,
        step: int = 10,
        *,
        adjuster: Optional[Callable[[int], None]] = None,
        run_async: bool = True,
    ) -> None:
        if step <= 0:
            raise ValueError(f"Brightness step must be positive, got {step}")
        self.step = step
        self._adjuster = adjuster
        self._run_async = run_async
        self.step_spec = ActionStepSpec(default=step, min_value=1, max_value=50, unit="%")
        self.positive: BaseAction = _BrightnessStepAction(
            step,
            label="BRIGHTNESS +",
            adjuster=adjuster,
            run_async=run_async,
        )
        self.negative: BaseAction = _BrightnessStepAction(
            -step,
            label="BRIGHTNESS -",
            adjuster=adjuster,
            run_async=run_async,
        )

    def with_step(self, step: int) -> BrightnessAction:
        """Returns a BrightnessAction configured with a per-binding step percentage."""
        return BrightnessAction(
            step=step,
            adjuster=self._adjuster,
            run_async=self._run_async,
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers Windows display brightness actions."""
    brightness = BrightnessAction(step=action_cfg.brightness_step)
    return {
        "brightness": brightness,
        "brightness_up": brightness.positive,
        "brightness_down": brightness.negative,
    }
