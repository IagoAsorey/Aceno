"""Entry point for the Gesture System Control application."""

from __future__ import annotations

import argparse
from pathlib import Path
import signal
import sys

from src.config.loader import load_config
from src.config.schema import DEFAULT_CONFIG_PATH
from src.core.engine import build_engine


def parse_args() -> argparse.Namespace:
    """Parses command-line arguments."""
    parser = argparse.ArgumentParser(
        description="Real-time hand gesture control for system volume, brightness, and media."
    )
    preview_group = parser.add_mutually_exclusive_group()
    preview_group.add_argument(
        "--preview",
        dest="preview",
        action="store_true",
        help="Show the real-time camera preview window.",
    )
    preview_group.add_argument(
        "--no-preview",
        "--headless",
        dest="preview",
        action="store_false",
        help="Run in the background without opening a camera preview window.",
    )
    parser.set_defaults(preview=None)

    parser.add_argument(
        "--camera",
        type=int,
        default=None,
        help="Override video capture device index from configuration.",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG_PATH,
        help=f"Path to TOML configuration file (default: {DEFAULT_CONFIG_PATH}).",
    )
    return parser.parse_args()


def main() -> None:
    """Loads configuration, applies CLI overrides, and runs the GestureEngine."""
    args = parse_args()

    try:
        app_config = load_config(args.config)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.preview is not None:
        app_config.ui.show_preview = args.preview
    if args.camera is not None:
        app_config.camera.index = args.camera

    should_stop = False

    def handle_signal(_sig: int, _frame) -> None:
        nonlocal should_stop
        should_stop = True

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    # Automatically reap finished background child processes to prevent zombies
    if hasattr(signal, "SIGCHLD"):
        signal.signal(signal.SIGCHLD, signal.SIG_IGN)

    mode_str = (
        "with preview window (press ESC or 'q' to exit)"
        if app_config.ui.show_preview
        else "in headless background mode"
    )
    print(f"Gesture System Control started {mode_str}.")

    try:
        engine = build_engine(app_config)
        engine.run(stop_check=lambda: should_stop)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
