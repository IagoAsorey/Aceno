# Aceno

Control your desktop system in real time by mapping left, right, and two-hand webcam gestures to actions, powered by **OpenCV** and **MediaPipe Tasks** (`HandLandmarker`), with a zero-dependency local Web UI.

## Features

- **Symmetric `pinch` & `pose` Gesture Families:** Both pinch grips (`1` = touched, `0` = separated) and extended-finger poses (`1` = extended, `0` = folded) support static holds, rotary `wheel` control, and directional `swipe` control.
- **Per-Binding Tuning:** Configure travel/rotation thresholds (`threshold`), axis inversion (`invert`), and gradual action increments (`step`) individually per binding rule.
- **Local Web UI (`--ui` / `--edit`):**
  - Interactive SVG hand selector synced with `[thumb, index, middle, ring, pinky]` masks.
  - Hand-grouped columns (`Left`, `Right`, `Both`) with pointer drag-and-drop across columns and filter tabs.
  - Adaptive system light/dark theme with hand-coded colors (crimson for left, cobalt for right, violet for both and brand controls).
  - Sticky control sidebar with an on-demand collapsible MJPEG camera preview rendering hand skeletons and HUD overlays in the same hand colors.
  - Atomic TOML persistence (`src/config/writer.py`) preserving file comments and hot-reloading active `GestureEngine` bindings immediately on save.
- **Extensible OS Backends, Custom Actions & Profiles:** Auto-discovered cross-platform `linux` and `windows` action modules (`backend = "auto"` selects the OS backend at runtime), user-defined `[actions.custom.<name>]` shell commands, and switchable `[profiles.*]` binding sets.
- **Layered Modular Pipeline:** Decoupled camera capture, frame/landmark preprocessing (`auto_gamma`, `clahe`, `one_euro`, `hand_scale`), MediaPipe detection, gesture tracking, routing, OS actions, and visualizers with adaptive low-FPS idle throttling.

## Project Structure

```text
Aceno/
├── .github/
│   ├── pull_request_template.md    # PR checklist for automated and manual QA
│   └── workflows/
│       ├── release.yml             # Tag-triggered multi-OS packaging & GitHub Release pipeline
│       └── tests.yml               # Linux & Windows CI running pytest
├── scripts/
│   ├── aceno.spec                  # PyInstaller --onedir build specification
│   ├── aceno.svg                   # Application icon for Linux AppImage
│   ├── build_release.py            # Cross-platform build, smoke test & artifact packager
│   └── download_model.py           # MediaPipe model downloader with SHA-256 verification
├── config/
│   └── local.toml                  # Auto-generated user TOML configuration (gitignored)
├── docs/
│   └── MANUAL_TESTING.md           # Hardware, gesture, OS action, and Web UI QA checklist
├── src/
│   ├── core/                       # Shared contracts (types.py) and GestureEngine
│   ├── config/                     # Schema (schema.py), base preset (defaults.py), loader, and atomic TOML writer
│   ├── camera/                     # FrameSource contract, cross-platform backend resolution, and OpenCVCamera
│   ├── processing/                 # Frame preprocessing and landmark smoothing/normalization pipelines
│   ├── detection/                  # HandDetectorBackend contract and MediaPipeHandDetector
│   ├── gestures/                   # Pinch & Pose recognizers, movement trackers, GestureRegistry
│   ├── routing/                    # GestureRouter resolving events to binding rules
│   ├── actions/
│   │   ├── base.py                 # BaseAction, AxisAction, CommandAction, CallbackAction
│   │   ├── registry.py             # OS auto-detection backend registry and custom command wiring
│   │   └── backends/
│   │       ├── linux/              # Cross-distro Linux audio, brightness, microphone, and desktop actions
│   │       └── windows/            # Windows 11/10 Core Audio, WMI/DDC brightness, and Win32 input actions
│   └── ui/
│       ├── base.py                 # BaseVisualizer contract
│       ├── opencv_hud.py           # Hand skeleton and HUD overlay renderer
│       └── web/
│           ├── catalog.py          # Dynamic action/gesture discovery and payload validation
│           ├── server.py           # ThreadingHTTPServer serving API endpoints and MJPEG stream
│           ├── stream.py           # Thread-safe VideoStreamHub and WebStreamVisualizer
│           └── static/             # Vanilla HTML/CSS/JS frontend (index.html, styles.css, app.js)
├── tests/                          # Pure-Python pytest unit and integration suite
├── models/                         # Auto-downloaded MediaPipe .task model bundle (gitignored)
├── main.py                         # CLI entry point
├── pyproject.toml                  # PEP 621 package metadata, dependencies, and pytest config
└── README.md                       # Project documentation
```

## Requirements

- Python 3.11+
- Webcam
- **Linux** utilities (auto-detected with graceful fallbacks):
  - Audio & microphone: `wpctl` (PipeWire) or `pactl` (PulseAudio) or `amixer` (ALSA)
  - Media playback: `playerctl` or native D-Bus MPRIS (`gdbus` / `dbus-send`)
  - Display brightness: `brightnessctl` or `light` or `busctl` (systemd-logind)
  - Window/workspace/tab switching (v1): Hyprland (`hyprctl`) + `wtype`
- **Windows 11 (and Windows 10):**
  - Windows-only Python dependencies (`pycaw`, `comtypes`, `screen-brightness-control`) are installed automatically via environment markers in `pyproject.toml`.
  - Media keys, Virtual Desktops (`Win+Ctrl+Left/Right`), window cycling (`Alt+Esc`), and browser tabs (`Ctrl+Tab`) use native Win32 `SendInput` with zero external tools.

## Installation

1. Create and activate a virtual environment, then install the project and its dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
# Or include dev tooling (pytest) for running the test suite:
pip install -e ".[dev]"
```

*(Note: The official MediaPipe `hand_landmarker.task` model is automatically downloaded into `models/hand_landmarker.task` on first engine run if not already present).*

## Usage

Aceno runs in one of two mutually exclusive modes:

- **Default Mode (Engine + Web UI with embedded camera preview):**
  ```bash
  aceno
  # or explicitly:
  aceno --ui
  # or without installing:
  python main.py
  ```

- **Editor-Only Mode (Web UI without starting the camera or MediaPipe):**
  ```bash
  aceno --edit
  ```

- **Background Autostart / Additional Options:**
  ```bash
  aceno --no-browser --camera 1 --config path/to/custom.toml --port 9000
  ```
  - `--no-browser`: Start silently without opening a browser tab automatically (the Web UI stays available on demand at `http://127.0.0.1:8765`).
  - `--camera <index>`: Override camera device index from configuration.
  - `--config <path>`: Path to a custom TOML file (defaults to `config/local.toml`, auto-generated on first run from `src/config/defaults.py`; unspecified settings inherit schema defaults).
  - `--port <port>`: Local Web UI HTTP port (default: `8765`).

## Configuration (`config/local.toml`)

On first run, Aceno creates `config/local.toml` (gitignored) from the built-in base preset in `src/config/defaults.py`. Bindings map `(hand, gesture, fingers)` rules under `[[bindings.Right]]`, `[[bindings.Left]]`, or `[[bindings.Any]]`:

```toml
[[bindings.Right]]
gesture = "pinch_wheel"
fingers = [1, 1, 0, 0, 0] # [thumb, index, middle, ring, pinky]
action = "volume"
threshold = 0.12          # Optional per-binding travel/angle threshold
step = 10                 # Optional per-binding gradual step increment
invert = false            # Optional direction inversion for axis actions
```

Custom shell actions (`[actions.custom.<name>]`) and switchable binding profiles (`[[profiles.<name>.<Hand>]]`) can also be configured directly in TOML.

## Testing

### Automated Tests (`pytest`)

The suite under `tests/` is pure Python with lightweight mocks and requires neither a physical webcam nor MediaPipe/OpenCV installed at test time:

```bash
pytest -v                         # Run full suite (or .venv/bin/pytest -v)
pytest -v tests/test_gestures.py  # Run a single module
pytest -v -k "pause"              # Filter tests by keyword
```

GitHub Actions (`.github/workflows/tests.yml`) runs `pytest -v` automatically on pushes and pull requests targeting `develop` and `main` across **Linux** and **Windows** (`Python 3.11` and `3.12`).

### Manual Hardware & OS QA

For testing real webcam capture, low-light preprocessing, gesture ergonomics, real desktop actions, and Web UI interactions, follow the checklist in `docs/MANUAL_TESTING.md`.

## Packaging & Releases

Aceno uses a single codebase to produce standalone multi-OS releases automatically via GitHub Actions (`.github/workflows/release.yml`):

- **Windows:** `Aceno-<tag>-windows-x64.zip` (portable bundle containing `aceno.exe`, Web UI assets, and `hand_landmarker.task`).
- **Linux:** `Aceno-<tag>-linux-x86_64.AppImage` (portable single-file AppImage containing the full runtime and `hand_landmarker.task`).
- **Offline & read-only safe:** Packaged builds load the bundled model offline and store user configuration in standard OS user directories (`~/.config/aceno/local.toml` on Linux, `%APPDATA%\Aceno\local.toml` on Windows).

### Publishing a New Release

1. Merge `develop` into `main` and ensure `[project].version` in `pyproject.toml` matches the release version (e.g. `1.0.0`).
2. Create and push an annotated semantic version tag on `main`:
   ```bash
   git checkout main && git pull
   git tag -a v1.0.0 -m "Release v1.0.0"
   git push origin v1.0.0
   ```
3. `.github/workflows/release.yml` automatically validates the tag against `main` and `pyproject.toml`, runs `pytest` on Linux and Windows, builds and smoke-tests both artifacts, generates `SHA256SUMS.txt`, and publishes a unified GitHub Release.

To test packaging locally:
```bash
pip install -e . pyinstaller
python scripts/build_release.py
```
