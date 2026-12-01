"""Zero-dependency local HTTP server for editing gesture-to-action bindings."""

from __future__ import annotations

from functools import partial
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import re
import threading
import tomllib
from typing import Callable, Optional
from urllib.parse import urlparse
import webbrowser

from src.config.loader import load_config
from src.config.schema import DEFAULT_CONFIG_PATH, BindingRule
from src.config.writer import save_bindings
from src.ui.web.catalog import (
    build_catalog,
    serialize_bindings,
    validate_and_parse_bindings_payload,
)

STATIC_DIR = Path(__file__).resolve().parent / "static"
OMARCHY_COLORS_PATH = Path.home() / ".config" / "omarchy" / "current" / "theme" / "colors.toml"
_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}([0-9a-fA-F]{2})?$")

# Maps Omarchy theme palette keys to CSS custom properties in styles.css.
_OMARCHY_CSS_MAP: dict[str, str] = {
    "background": "--bg",
    "foreground": "--text",
    "color0": "--surface",
    "color8": "--muted",
    "color4": "--accent",
    "color2": "--ok",
    "color3": "--warn",
    "color1": "--danger",
}


def _read_omarchy_theme_css() -> str:
    """Builds optional CSS custom properties from Omarchy's current theme colors."""
    if not OMARCHY_COLORS_PATH.is_file():
        return ""
    try:
        raw = tomllib.loads(OMARCHY_COLORS_PATH.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return ""

    palette = raw.get("colors", raw)
    if not isinstance(palette, dict):
        return ""

    declarations: list[str] = []
    for key, css_var in _OMARCHY_CSS_MAP.items():
        val = palette.get(key)
        if isinstance(val, str) and _HEX_COLOR_RE.match(val.strip()):
            declarations.append(f"  {css_var}: {val.strip()};")
    if not declarations:
        return ""
    return ":root {\n" + "\n".join(declarations) + "\n}\n"


class _ConfigUIHandler(BaseHTTPRequestHandler):
    """Serves the local configuration UI and JSON bindings endpoints."""

    def __init__(
        self,
        *args,
        config_path: Path,
        on_save: Optional[Callable[[dict[str, list[BindingRule]]], None]] = None,
        **kwargs,
    ) -> None:
        self.config_path = config_path
        self.on_save = on_save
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

    def do_GET(self) -> None:
        """Handles static assets, dynamic theme CSS, and initial /api/state queries."""
        route = urlparse(self.path).path
        if route == "/":
            self._serve_static("index.html", "text/html; charset=utf-8")
        elif route == "/styles.css":
            self._serve_static("styles.css", "text/css; charset=utf-8")
        elif route == "/app.js":
            self._serve_static("app.js", "application/javascript; charset=utf-8")
        elif route == "/theme.css":
            css = _read_omarchy_theme_css().encode("utf-8")
            self._send_bytes(HTTPStatus.OK, "text/css; charset=utf-8", css)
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
            self._send_json(
                HTTPStatus.OK,
                {
                    "ok": True,
                    "config_path": str(self.config_path),
                    "bindings": bindings,
                    "catalog": catalog,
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

        app_config = load_config(self.config_path)
        catalog = build_catalog(app_config)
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
) -> ThreadingHTTPServer:
    """Creates a ThreadingHTTPServer bound to localhost for the Web Config UI."""
    handler = partial(_ConfigUIHandler, config_path=config_path, on_save=on_save)
    ThreadingHTTPServer.allow_reuse_address = True
    return ThreadingHTTPServer((host, port), handler)


def start_config_ui_background(
    config_path: Path = DEFAULT_CONFIG_PATH,
    host: str = "127.0.0.1",
    port: int = 8765,
    open_browser: bool = False,
    on_save: Optional[Callable[[dict[str, list[BindingRule]]], None]] = None,
) -> tuple[ThreadingHTTPServer, threading.Thread]:
    """Starts the Web Config UI server in a daemon thread and returns (server, thread)."""
    server = create_web_server(
        config_path=config_path, host=host, port=port, on_save=on_save
    )
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    thread = threading.Thread(
        target=server.serve_forever,
        name="GestureConfigWebUI",
        daemon=True,
    )
    thread.start()
    print(f"Config Web UI available at {url}")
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
    server = create_web_server(config_path=config_path, host=host, port=port)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}"
    print(f"Config Web UI running at {url} (editing {config_path}). Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nConfig Web UI stopped.")
    finally:
        server.shutdown()
        server.server_close()
