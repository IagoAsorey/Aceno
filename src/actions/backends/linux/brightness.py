"""Cross-distro Linux display brightness actions."""

from __future__ import annotations

from pathlib import Path
import shutil
import subprocess
from typing import TYPE_CHECKING, Optional

from src.actions.backends.linux.providers import (
    get_provider_preference,
    resolve_cli_provider,
    warn_once,
)
from src.actions.base import (
    ActionStepSpec,
    AxisAction,
    BaseAction,
    CommandAction,
)

if TYPE_CHECKING:
    from src.config.schema import ActionConfig

BRIGHTNESS_PROVIDERS: tuple[str, ...] = ("brightnessctl", "light", "busctl")
BRIGHTNESS_PROVIDER_ALIASES: dict[str, tuple[str, ...]] = {
    "logind": ("busctl",),
}
BACKLIGHT_SYSFS_DIR = Path("/sys/class/backlight")


def _resolve_brightness_provider(preference: str = "auto") -> str:
    """Resolves the Linux brightness provider with brightnessctl -> light -> logind busctl."""
    resolved = resolve_cli_provider(
        preference,
        BRIGHTNESS_PROVIDERS,
        category="brightness",
        aliases=BRIGHTNESS_PROVIDER_ALIASES,
    )
    if resolved is None:
        warn_once(
            "linux-brightness-missing",
            "No supported Linux brightness CLI found (tried: brightnessctl, light, busctl).",
        )
        return "brightnessctl"
    return resolved


def _find_backlight_device(sysfs_dir: Path = BACKLIGHT_SYSFS_DIR) -> Optional[Path]:
    """Finds the first backlight device under /sys/class/backlight."""
    if not sysfs_dir.is_dir():
        return None
    for entry in sorted(sysfs_dir.iterdir()):
        if (entry / "brightness").is_file() and (entry / "max_brightness").is_file():
            return entry
    return None


class _LogindBrightnessStepAction(BaseAction):
    """Adjusts sysfs backlight brightness via systemd-logind D-Bus SetBrightness."""

    def __init__(
        self,
        delta_percent: int,
        label: str,
        *,
        sysfs_dir: Path = BACKLIGHT_SYSFS_DIR,
    ) -> None:
        self.delta_percent = delta_percent
        self.label = label
        self.binary_name = "busctl"
        self.binary_path = shutil.which("busctl")
        self._sysfs_dir = sysfs_dir
        if not self.binary_path:
            warn_once("missing-bin-busctl", "'busctl' not found in PATH.")

    def execute(self) -> str:
        """Computes the target backlight level and calls logind SetBrightness asynchronously."""
        if not self.binary_path:
            return self.label
        device = _find_backlight_device(self._sysfs_dir)
        if device is None:
            return self.label
        try:
            current = int((device / "brightness").read_text(encoding="utf-8").strip())
            maximum = int((device / "max_brightness").read_text(encoding="utf-8").strip())
        except (OSError, ValueError):
            return self.label
        if maximum <= 0:
            return self.label

        delta_raw = max(1, round(maximum * abs(self.delta_percent) / 100.0))
        if self.delta_percent >= 0:
            target = min(maximum, current + delta_raw)
        else:
            target = max(1, current - delta_raw)

        cmd = [
            self.binary_path,
            "call",
            "org.freedesktop.login1",
            "/org/freedesktop/login1/session/auto",
            "org.freedesktop.login1.Session",
            "SetBrightness",
            "ssu",
            "backlight",
            device.name,
            str(target),
        ]
        try:
            subprocess.Popen(
                cmd,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError:
            pass
        return self.label


class BrightnessAction(AxisAction):
    """Adjusts Linux display brightness via brightnessctl, light, or logind busctl."""

    def __init__(
        self,
        step: int = 10,
        provider: str = "auto",
        *,
        sysfs_dir: Path = BACKLIGHT_SYSFS_DIR,
    ) -> None:
        if step <= 0:
            raise ValueError(f"Brightness step must be positive, got {step}")
        self.step = step
        self.provider = _resolve_brightness_provider(provider)
        self._sysfs_dir = sysfs_dir
        self.step_spec = ActionStepSpec(default=step, min_value=1, max_value=50, unit="%")

        if self.provider == "brightnessctl":
            self.positive: BaseAction = CommandAction(
                binary_name="brightnessctl",
                args=["set", f"+{step}%"],
                label="BRIGHTNESS +",
            )
            self.negative: BaseAction = CommandAction(
                binary_name="brightnessctl",
                args=["set", f"{step}%-"],
                label="BRIGHTNESS -",
            )
        elif self.provider == "light":
            self.positive = CommandAction(
                binary_name="light",
                args=["-A", str(step)],
                label="BRIGHTNESS +",
            )
            self.negative = CommandAction(
                binary_name="light",
                args=["-U", str(step)],
                label="BRIGHTNESS -",
            )
        else:
            self.positive = _LogindBrightnessStepAction(
                delta_percent=step,
                label="BRIGHTNESS +",
                sysfs_dir=sysfs_dir,
            )
            self.negative = _LogindBrightnessStepAction(
                delta_percent=-step,
                label="BRIGHTNESS -",
                sysfs_dir=sysfs_dir,
            )

    def with_step(self, step: int) -> BrightnessAction:
        """Returns a BrightnessAction configured with a per-binding step percentage."""
        return BrightnessAction(
            step=step,
            provider=self.provider,
            sysfs_dir=self._sysfs_dir,
        )


def build_actions(action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
    """Registers cross-distro Linux display brightness actions."""
    pref = get_provider_preference(action_cfg, "brightness")
    brightness = BrightnessAction(step=action_cfg.brightness_step, provider=pref)
    return {
        "brightness": brightness,
        "brightness_up": brightness.positive,
        "brightness_down": brightness.negative,
    }
