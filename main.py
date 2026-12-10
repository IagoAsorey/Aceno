"""Entry point for the Aceno hand gesture control application."""

from __future__ import annotations

import argparse
from pathlib import Path
import signal
import sys
from types import FrameType
from typing import Callable, Optional, Sequence

from src.config.loader import load_config
from src.config.schema import DEFAULT_CONFIG_PATH, AppConfig
from src.ui.web.server import run_config_ui, start_config_ui_background
from src.ui.web.stream import VideoStreamHub, WebStreamVisualizer

DEFAULT_PORT = 8765


def _parse_port(value: str) -> int:
    """Parses and validates a TCP port number in the range 0..65535."""
    try:
        port = int(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"invalid port value: '{value}'") from exc

    if not 0 <= port <= 65535:
        raise argparse.ArgumentTypeError(
            f"port must be between 0 and 65535 (got {port})"
        )
    return port


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    """Parses CLI flags into an execution mode and configuration overrides."""
    parser = argparse.ArgumentParser(
        description="Aceno — Real-time webcam hand gesture control for desktop actions."
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--ui",
        dest="mode",
        action="store_const",
        const="ui",
        help="Run the gesture engine alongside the local Web UI (default).",
    )
    mode_group.add_argument(
        "--edit",
        dest="mode",
        action="store_const",
        const="edit",
        help="Launch only the local Web UI to edit gesture bindings without starting the camera.",
    )
    parser.set_defaults(mode="ui")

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
    parser.add_argument(
        "--port",
        type=_parse_port,
        default=DEFAULT_PORT,
        help=f"Port for the local Web UI (default: {DEFAULT_PORT}).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the Web UI in a browser.",
    )
    return parser.parse_args(argv)


def _install_signal_handlers() -> Callable[[], bool]:
    """Installs graceful shutdown signal handlers and returns a stop_check predicate."""
    should_stop = False

    def handle_signal(_sig: int, _frame: Optional[FrameType]) -> None:
        nonlocal should_stop
        should_stop = True

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)
    # Automatically reap finished background child processes to prevent zombies.
    if hasattr(signal, "SIGCHLD"):
        signal.signal(signal.SIGCHLD, signal.SIG_IGN)

    return lambda: should_stop


def _run_engine_with_ui(
    app_config: AppConfig,
    args: argparse.Namespace,
    stop_check: Callable[[], bool],
) -> None:
    """Starts the gesture engine paired with the local Web UI and MJPEG stream."""
    # Deferred import keeps --edit mode lightweight without loading detector/camera modules.
    from src.core.engine import build_engine

    web_server = None
    video_hub = VideoStreamHub()
    try:
        web_visualizer = WebStreamVisualizer(video_hub)
        engine = build_engine(
            app_config, config_path=args.config, visualizer=web_visualizer
        )
        # Reload active engine bindings immediately whenever Save is clicked in the Web UI.
        web_server, _ = start_config_ui_background(
            config_path=args.config,
            port=args.port,
            open_browser=not args.no_browser,
            on_save=engine.reload_bindings,
            video_hub=video_hub,
            preview_default_on=app_config.ui.show_preview,
        )
        print("Aceno started with Web UI (embedded camera preview).")
        engine.run(stop_check=stop_check)
    finally:
        # Close the stream hub before shutting down the HTTP server so active MJPEG connections exit immediately.
        video_hub.close()
        if web_server is not None:
            web_server.shutdown()
            web_server.server_close()


def main(argv: Optional[Sequence[str]] = None) -> None:
    """Loads configuration, applies CLI overrides, and runs Aceno in the selected mode."""
    args = parse_args(argv)

    # Editor-only mode skips camera/MediaPipe initialization completely.
    if args.mode == "edit":
        try:
            run_config_ui(
                config_path=args.config,
                port=args.port,
                open_browser=not args.no_browser,
            )
        except OSError as exc:
            print(f"Error: {exc}", file=sys.stderr)
            sys.exit(1)
        return

    try:
        app_config = load_config(args.config)
    except (FileNotFoundError, ValueError) as exc:
        print(f"Configuration error: {exc}", file=sys.stderr)
        sys.exit(1)

    if args.camera is not None:
        app_config.camera.index = args.camera

    stop_check = _install_signal_handlers()

    try:
        _run_engine_with_ui(app_config, args, stop_check)
    except (RuntimeError, ValueError, OSError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
