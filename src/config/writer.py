"""Safe TOML bindings writer preserving comments and non-binding configuration."""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import tempfile
import tomllib
from typing import Any

from src.config.schema import DEFAULT_CONFIG_PATH, BindingRule
from src.core.types import FINGER_NAMES

_BINDING_HEADER_RE = re.compile(r"^\s*\[\[bindings\.[^\]]+\]\]\s*(?:#.*)?$")
_SECTION_HEADER_RE = re.compile(r"^\s*\[[^\]]+\]\s*(?:#.*)?$")
HAND_ORDER: tuple[str, ...] = ("Right", "Left", "Any")


def normalize_fingers(fingers: Any) -> tuple[str, ...]:
    """Validates and normalizes finger configuration into a canonical tuple.

    Supports:
      - Binary 0/1 sequences, e.g. [1, 1, 0, 0, 0] (thumb, index, middle, ring, pinky).
      - Sequence of names, e.g. ("thumb", "index") or ["thumb", "middle"].
    """
    if (
        isinstance(fingers, (list, tuple))
        and fingers
        and all(isinstance(x, (int, bool)) for x in fingers)
    ):
        if len(fingers) != len(FINGER_NAMES):
            raise ValueError(
                "Binary finger array must have exactly 5 elements "
                f"[thumb, index, middle, ring, pinky], got {fingers}"
            )
        if not all(int(x) in (0, 1) for x in fingers):
            raise ValueError(
                f"Binary finger array elements must be strictly 0 or 1, got {fingers}"
            )
        return tuple(name for name, active in zip(FINGER_NAMES, fingers) if active)

    cleaned = {str(f).strip().lower() for f in fingers}
    unknown = cleaned - set(FINGER_NAMES)
    if unknown:
        raise ValueError(
            f"Unknown finger name(s): {sorted(unknown)}. "
            f"Valid fingers are: {list(FINGER_NAMES)}"
        )
    return tuple(f for f in FINGER_NAMES if f in cleaned)


def fingers_to_mask(fingers: tuple[str, ...]) -> list[int]:
    """Converts canonical finger names into a 5-element binary mask."""
    active = set(fingers)
    return [1 if name in active else 0 for name in FINGER_NAMES]


def ordered_hands(bindings: dict[str, list[BindingRule]]) -> list[str]:
    """Returns non-empty hand keys ordered consistently: Right, Left, Any, then sorted others."""
    priority = [hand for hand in HAND_ORDER if bindings.get(hand)]
    others = sorted(
        hand for hand, rules in bindings.items() if hand not in HAND_ORDER and rules
    )
    return [*priority, *others]


def format_bindings_toml(bindings: dict[str, list[BindingRule]]) -> str:
    """Formats binding rules into human-readable [[bindings.<Hand>]] TOML blocks."""
    blocks: list[str] = []
    for hand in ordered_hands(bindings):
        for rule in bindings[hand]:
            lines = [
                f"[[bindings.{hand}]]",
                f"gesture = {json.dumps(rule.gesture)}",
            ]
            if rule.fingers is not None:
                mask = ", ".join(str(bit) for bit in fingers_to_mask(rule.fingers))
                lines.append(f"fingers = [{mask}]")
            lines.append(f"action = {json.dumps(rule.action)}")
            if rule.invert:
                lines.append("invert = true")
            if rule.threshold is not None:
                lines.append(f"threshold = {round(rule.threshold, 4)}")
            if rule.step is not None:
                lines.append(f"step = {int(rule.step)}")
            blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def replace_bindings_section(
    toml_text: str, bindings: dict[str, list[BindingRule]]
) -> str:
    """Replaces existing [[bindings.*]] blocks while preserving all other TOML content."""
    lines = toml_text.splitlines()
    kept_before: list[str] = []
    kept_after: list[str] = []
    found_bindings = False
    in_bindings_block = False

    # Track the contiguous [[bindings.*]] block span so comments before it stay intact
    # and trailing sections (such as [profiles.*]) remain untouched.
    for line in lines:
        if _BINDING_HEADER_RE.match(line):
            found_bindings = True
            in_bindings_block = True
            continue

        if in_bindings_block:
            if _SECTION_HEADER_RE.match(line):
                in_bindings_block = False
                kept_after.append(line)
            continue

        if found_bindings:
            kept_after.append(line)
        else:
            kept_before.append(line)

    while kept_before and not kept_before[-1].strip():
        kept_before.pop()
    while kept_after and not kept_after[0].strip():
        kept_after.pop(0)

    rendered_bindings = format_bindings_toml(bindings)
    parts: list[str] = []
    if kept_before:
        parts.append("\n".join(kept_before))
    if rendered_bindings:
        parts.append(rendered_bindings)
    if kept_after:
        parts.append("\n".join(kept_after))

    if not parts:
        return ""
    return "\n\n".join(parts) + "\n"


def atomic_write_text(path: Path, content: str) -> None:
    """Atomically writes UTF-8 text to `path` via a sibling temporary file."""
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
        tmp_path = None
    finally:
        if tmp_path is not None and tmp_path.exists():
            tmp_path.unlink(missing_ok=True)


def save_bindings(
    bindings: dict[str, list[BindingRule]],
    path: Path = DEFAULT_CONFIG_PATH,
) -> None:
    """Validates and atomically persists updated [[bindings.*]] rules into a TOML file."""
    # Local import avoids circular dependency between config loader and writer.
    from src.config.loader import parse_bindings

    original_text = path.read_text(encoding="utf-8")
    updated_text = replace_bindings_section(original_text, bindings)

    # Validate syntax and schema before touching the target file
    parsed_toml = tomllib.loads(updated_text)
    parse_bindings(parsed_toml.get("bindings", {}))

    atomic_write_text(path, updated_text)
