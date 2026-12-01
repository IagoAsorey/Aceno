"""Base interfaces for executable system actions and OS backends."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
import shutil
import subprocess
import sys
from typing import TYPE_CHECKING, Callable, Optional

if TYPE_CHECKING:
    from src.config.schema import ActionConfig

_WARNED_BINARIES: set[str] = set()


def _resolve_binary(binary_name: str) -> Optional[str]:
    """Resolves a CLI binary in PATH and logs a one-time warning if missing."""
    path = shutil.which(binary_name)
    if not path and binary_name not in _WARNED_BINARIES:
        _WARNED_BINARIES.add(binary_name)
        print(f"Warning: '{binary_name}' not found in PATH.", file=sys.stderr)
    return path


class BaseAction(ABC):
    """Base interface for all executable system actions."""

    label: str
    color: tuple[int, int, int] = (0, 255, 0)

    @abstractmethod
    def execute(self) -> str:
        """Executes the action and returns its HUD display label."""


class CommandAction(BaseAction):
    """Base action that executes an external CLI command asynchronously."""

    def __init__(
        self,
        binary_name: str,
        args: list[str],
        label: str,
        color: tuple[int, int, int] = (0, 255, 0),
    ) -> None:
        self.binary_name = binary_name
        self.binary_path = _resolve_binary(binary_name)
        self.args = args
        self.label = label
        self.color = color

    def execute(self) -> str:
        """Spawns the configured CLI command without blocking the main loop."""
        if self.binary_path:
            try:
                subprocess.Popen(
                    [self.binary_path, *self.args],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except OSError:
                pass
        return self.label


class CallbackAction(BaseAction):
    """Action that invokes an in-process Python callback (e.g. engine controls)."""

    def __init__(
        self,
        callback: Callable[[], Optional[str]],
        label: str,
        color: tuple[int, int, int] = (255, 255, 0),
    ) -> None:
        self.callback = callback
        self.label = label
        self.color = color

    def execute(self) -> str:
        """Runs the callback and returns its label or fallback self.label."""
        result = self.callback()
        return result if result is not None else self.label


@dataclass(frozen=True, slots=True)
class ActionStepSpec:
    """Declares configurable increment bounds for gradual AxisActions."""

    default: int
    min_value: int = 1
    max_value: int = 50
    unit: str = "%"


class AxisAction(ABC):
    """Bidirectional action pairing positive (+) and negative (-) BaseActions."""

    positive: BaseAction
    negative: BaseAction
    step_spec: Optional[ActionStepSpec] = None

    def with_step(self, step: int) -> AxisAction:
        """Returns a copy configured with the given increment step, if supported."""
        return self

    def for_direction(self, positive: bool) -> BaseAction:
        """Returns the BaseAction corresponding to the requested direction."""
        return self.positive if positive else self.negative

    def execute_direction(self, positive: bool) -> str:
        """Executes the positive or negative action and returns its HUD display label."""
        return self.for_direction(positive).execute()


class AxisCommandAction(AxisAction):
    """Bidirectional CommandAction executing positive or negative CLI arguments."""

    def __init__(
        self,
        binary_name: str,
        positive_args: list[str],
        negative_args: list[str],
        positive_label: str,
        negative_label: str,
        positive_color: tuple[int, int, int] = (0, 255, 0),
        negative_color: tuple[int, int, int] = (0, 0, 255),
    ) -> None:
        self.positive = CommandAction(
            binary_name=binary_name,
            args=positive_args,
            label=positive_label,
            color=positive_color,
        )
        self.negative = CommandAction(
            binary_name=binary_name,
            args=negative_args,
            label=negative_label,
            color=negative_color,
        )


class ActionBackend(ABC):
    """Interface for OS-specific action backends (e.g. omarchy, linux, windows)."""

    name: str

    @abstractmethod
    def build_actions(self, action_cfg: ActionConfig) -> dict[str, BaseAction | AxisAction]:
        """Creates the action registry supported by this OS backend."""
