"""Zero-dependency local HTTP server for editing gesture-to-action bindings."""

from __future__ import annotations

from contextlib import nullcontext
from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import select
import socket
import threading
from typing import Callable, Optional
from urllib.parse import urlparse
import webbrowser

from src.config.defaults import ensure_config_file
from src.config.loader import load_config
from src.config.paths import get_web_static_dir
from src.config.schema import DEFAULT_CONFIG_PATH, BindingRule
from src.config.writer import save_bindings
from src.ui.web.catalog import (
    build_catalog,
    serialize_bindings,
    validate_and_parse_bindings_payload,
)
from src.ui.web.stream import VideoStreamHub

STATIC_DIR = get_web_static_dir()

_STATIC_ROUTES: dict[str, tuple[str, str]] = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/styles.css": ("styles.css", "text/css; charset=utf-8"),
    "/app.js": ("app.js", "application/javascript; charset=utf-8"),
    "/favicon.png": ("aceno-logo.png", "image/png"),
    "/aceno-logo.png": ("aceno-logo.png", "image/png"),
}


class _WebUIServer(ThreadingHTTPServer):
    """Multi-threaded HTTP server configured with daemon worker threads for long-lived streams."""

    allow_reuse_address = True
    daemon_threads = True

    def __init__(self, server_address, RequestHandlerClass) -> None:
        self.save_lock = threading.Lock()
        super().__init__(server_address, RequestHandlerClass)


class _ConfigUIHandler(BaseHTTPRequestHandler):
    """Serves the local configuration UI, JSON bindings endpoints, and optional MJPEG stream."""

    def __init__(
        self,
        *args,
        config_path: Path,
        on_save: Optional[Callable[[dict[str, list[BindingRule]]], None]] = None,
        video_hub: Optional[VideoStreamHub] = None,
        preview_default_on: bool = True,
        **kwargs,
    ) -> None:
        self.config_path = config_path
        self.on_save = on_save
        self.video_hub = video_hub
        self.preview_default_on = preview_default_on
        super().__init__(*args, **kwargs)

    def log_message(self, format: str, *args) -> None:
        """Suppresses noisy per-request stderr logs from BaseHTTPRequestHandler."""
        return

    def _send_bytes(self, status: int, content_type: str, body: bytes) -> None:
        """Writes an HTTP response with Cache-Control disabled for live static edits."""
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_json(self, status: int, payload: dict) -> None:
        """Serializes a dictionary payload as UTF-8 JSON."""
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self._send_bytes(status, "application/json; charset=utf-8", encoded)

    def _serve_static(self, filename: str, content_type: str) -> None:
        """Serves a static frontend asset from STATIC_DIR."""
        target = STATIC_DIR / filename
        if not target.is_file():
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return
        self._send_bytes(HTTPStatus.OK, content_type, target.read_bytes())

    def _is_client_disconnected(self) -> bool:
        """Non-blocking check for TCP EOF/reset on the active client socket."""
        sock = getattr(self, "connection", None)
        if sock is None:
            return True
        try:
            readable, _, errored = select.select([sock], [], [sock], 0)
            if errored:
                return True
            if readable:
                if hasattr(socket, "MSG_DONTWAIT"):
                    peek = sock.recv(1, socket.MSG_PEEK | socket.MSG_DONTWAIT)
                else:
                    # Windows lacks MSG_DONTWAIT; temporarily switch the socket non-blocking.
                    prev_timeout = sock.gettimeout()
                    sock.setblocking(False)
                    try:
                        peek = sock.recv(1, socket.MSG_PEEK)
                    finally:
                        sock.settimeout(prev_timeout)
                return peek == b""
        except BlockingIOError:
            return False
        except OSError:
            return True
        return False

    def _serve_mjpeg_stream(self) -> None:
        """Streams multipart JPEG frames over HTTP while the client stays connected."""
        if self.video_hub is None:
            self._send_json(
                HTTPStatus.NOT_FOUND,
                {
                    "ok": False,
                    "error": "Camera preview is unavailable in --edit mode. Start Aceno with --ui (or no mode flags).",
                },
            )
            return

        self.send_response(HTTPStatus.OK)
        self.send_header("Content-Type", "multipart/x-mixed-replace; boundary=frame")
        self.send_header(
            "Cache-Control", "no-store, no-cache, must-revalidate, max-age=0"
        )
        self.send_header("Pragma", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True

        try:
            for jpeg_bytes in self.video_hub.iter_frames(
                stop_check=self._is_client_disconnected
            ):
                header = (
                    "--frame\r\n"
                    "Content-Type: image/jpeg\r\n"
                    f"Content-Length: {len(jpeg_bytes)}\r\n\r\n"
                ).encode("ascii")
                self.wfile.write(header + jpeg_bytes + b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return

    def do_GET(self) -> None:
        """Handles static assets, /api/state queries, and the /api/video MJPEG stream."""
        route = urlparse(self.path).path
        if static_asset := _STATIC_ROUTES.get(route):
            filename, content_type = static_asset
            self._serve_static(filename, content_type)
        elif route == "/api/video":
            self._serve_mjpeg_stream()
        elif route == "/api/status":
            if self.video_hub is None:
                cam_status, cam_msg = "unavailable", ""
            else:
                cam_status, cam_msg = self.video_hub.get_status()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "camera_status": cam_status,
                    "camera_message": cam_msg,
                },
            )
        elif route == "/api/state":
            try:
                app_config = load_config(self.config_path)
                catalog = build_catalog(app_config)
                bindings = serialize_bindings(app_config.bindings, catalog)
            except Exception as exc:
                self._send_json(
                    HTTPStatus.INTERNAL_SERVER_ERROR,
                    {"ok": False, "errors": [str(exc)]},
                )
                return
            if self.video_hub is None:
                cam_status, cam_msg = "unavailable", ""
            else:
                cam_status, cam_msg = self.video_hub.get_status()
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "config_path": str(self.config_path),
                    "bindings": bindings,
                    "catalog": catalog,
                    "preview_available": self.video_hub is not None,
                    "preview_default_on": bool(
                        self.video_hub is not None and self.preview_default_on
                    ),
                    "camera_status": cam_status,
                    "camera_message": cam_msg,
                },
            )
        else:
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})

    def do_POST(self) -> None:
        """Validates and persists binding updates submitted via POST /api/bindings."""
        route = urlparse(self.path).path
        if route != "/api/bindings":
            self._send_json(HTTPStatus.NOT_FOUND, {"ok": False, "error": "Not found"})
            return

        try:
            content_length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "errors": ["Invalid Content-Length header."]},
            )
            return

        if content_length <= 0 or content_length > 1_000_000:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "errors": ["Empty or oversized JSON payload."]},
            )
            return

        try:
            raw_body = self.rfile.read(content_length)
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "errors": [f"Invalid JSON payload: {exc}"]},
            )
            return

        if not isinstance(payload, dict) or "bindings" not in payload:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "errors": ["Missing 'bindings' field in request."]},
            )
            return

        try:
            app_config = load_config(self.config_path)
            catalog = build_catalog(app_config)
        except Exception as exc:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"ok": False, "errors": [f"Failed to load configuration: {exc}"]},
            )
            return

        parsed_bindings, errors = validate_and_parse_bindings_payload(
            payload["bindings"], catalog
        )
        if errors:
            self._send_json(
                HTTPStatus.BAD_REQUEST,
                {"ok": False, "errors": errors},
            )
            return

        try:
            lock_ctx = getattr(self.server, "save_lock", None) or nullcontext()
            with lock_ctx:
                save_bindings(parsed_bindings, self.config_path)
                if self.on_save is not None:
                    self.on_save(parsed_bindings)
        except Exception as exc:
            self._send_json(
                HTTPStatus.INTERNAL_SERVER_ERROR,
                {"ok": False, "errors": [f"Failed to save configuration: {exc}"]},
            )
            return

        saved_serialized = serialize_bindings(parsed_bindings, catalog)
        self._send_json(
            HTTPStatus.OK,
            {
                "ok": True,
                "saved_count": len(saved_serialized),
                "bindings": saved_serialized,
            },
        )


def create_web_server(
    config_path: Path = DEFAULT_CONFIG_PATH,
    host: str = "127.0.0.1",
    port: int = 8765,
    on_save: Optional[Callable[[dict[str, list[BindingRule]]], None]] = None,
    video_hub: Optional[VideoStreamHub] = None,
    preview_default_on: bool = True,
) -> ThreadingHTTPServer:
    """Creates a ThreadingHTTPServer bound to localhost for the Web Config UI."""
    handler = partial(
        _ConfigUIHandler,
        config_path=config_path,
        on_save=on_save,
        video_hub=video_hub,
        preview_default_on=preview_default_on,
    )
    return _WebUIServer((host, port), handler)


def start_config_ui_background(
    config_path: Path = DEFAULT_CONFIG_PATH,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = False,
    on_save: Optional[Callable[[dict[str, list[BindingRule]]], None]] = None,
    video_hub: Optional[VideoStreamHub] = None,
    preview_default_on: bool = True,
) -> tuple[ThreadingHTTPServer, threading.Thread]:
    """Starts the Web Config UI server in a daemon thread and returns (server, thread)."""
    server = create_web_server(
        config_path=config_path,
        host=host,
        port=port,
        on_save=on_save,
        video_hub=video_hub,
        preview_default_on=preview_default_on,
    )
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    thread = threading.Thread(
        target=server.serve_forever,
        name="AcenoWebUI",
        daemon=True,
    )
    thread.start()
    print(f"Aceno Web UI available at {url}")
    if open_browser:
        webbrowser.open(url)
    return server, thread


def run_config_ui(
    config_path: Path = DEFAULT_CONFIG_PATH,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = True,
) -> None:
    """Runs the standalone Web Config UI server until interrupted (Ctrl+C)."""
    if config_path.resolve() == DEFAULT_CONFIG_PATH.resolve():
        ensure_config_file(config_path)
    server = create_web_server(config_path=config_path, host=host, port=port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    print(f"Aceno Web UI running at {url} (editing {config_path}). Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nAceno Web UI stopped.")
    finally:
        server.server_close()
