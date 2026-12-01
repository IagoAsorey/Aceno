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
    parser.add_argument(
        "--config-ui",
        action="store_true",
        help="Launch only the local Web UI to edit gesture bindings and exit.",
    )
    parser.add_argument(
        "--web-ui",
        action="store_true",
        help="Run the local Web Config UI alongside the gesture engine.",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8765,
        help="Port for the local Web Config UI (default: 8765).",
    )
    parser.add_argument(
        "--no-browser",
        action="store_true",
        help="Do not automatically open the Web Config UI in a browser.",
    )
    return parser.parse_args()


def main() -> None:
    """Loads configuration, applies CLI overrides, and runs the GestureEngine."""
    args = parse_args()

    # Standalone config editor skips camera/MediaPipe initialization completely.
    if args.config_ui:
        from src.ui.web.server import run_config_ui

        run_config_ui(
            config_path=args.config,
            port=args.port,
            open_browser=not args.no_browser,
        )
        return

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

    if args.web_ui:
        mode_str = "with Web UI (embedded camera preview)"
    elif app_config.ui.show_preview:
        mode_str = "with preview window (press ESC or 'q' to exit)"
    else:
        mode_str = "in headless background mode"
    print(f"Gesture System Control started {mode_str}.")

    web_server = None
    video_hub = None
    try:
        if args.web_ui:
            from src.ui.web.server import start_config_ui_background
            from src.ui.web.stream import VideoStreamHub, WebStreamVisualizer

            video_hub = VideoStreamHub()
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
        else:
            engine = build_engine(app_config, config_path=args.config)
        engine.run(stop_check=lambda: should_stop)
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        sys.exit(1)
    finally:
        if video_hub is not None:
            # Close the stream hub before shutting down the HTTP server so active MJPEG connections exit immediately.
            video_hub.close()
        if web_server is not None:
            web_server.shutdown()
            web_server.server_close()


if __name__ == "__main__":
    main()
