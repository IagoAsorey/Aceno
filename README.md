# Gesture System Control

Control your Linux system volume, display brightness, and media playback using real-time hand gestures via your webcam, powered by **OpenCV** and **MediaPipe Tasks** (`HandLandmarker`).

## Features

- **Symmetric `pinch` & `pose` Gesture Families:** Both pinch grips (`1` = touched, `0` = separated) and extended-finger poses (`1` = extended, `0` = folded) support static triggers, rotary `wheel` control, and 4-way `swipe` control.
- **External TOML Configuration (`config/default.toml`):** Remap hands, finger bitmasks (`[thumb, index, middle, ring, pinky]`), thresholds, and processing pipelines without editing Python code.
- **Layered Modular Architecture:** Camera capture, image/landmark processing, hand detection, gesture recognition, routing, OS action backends (`omarchy`), and OpenCV HUD rendering are decoupled behind explicit contracts.
- **Headless or Preview Mode:** Optional real-time OpenCV visualization window (`--preview` / `--no-preview`) decoupled from detection and OS actions.

## Project Structure

```text
Gesture-System-Control/
├── config/
│   └── default.toml            # Centralized TOML settings and gesture bindings
├── src/
│   ├── core/                   # Shared data contracts (types.py) and GestureEngine
│   ├── config/                 # Typed schema and TOML config loader
│   ├── camera/                 # FrameSource contract and OpenCVCamera
│   ├── processing/             # Image frame and landmark post-processing pipelines
│   ├── detection/              # HandDetectorBackend contract and MediaPipeHandDetector
│   ├── gestures/               # Pinch & Pose recognizers, movement trackers, GestureRegistry
│   ├── routing/                # GestureRouter mapping events to action names
│   ├── actions/                # ActionBackendRegistry and OS backends (backends/omarchy/)
│   └── ui/                     # BaseVisualizer contract and OpenCVVisualizer HUD
├── models/                     # Auto-downloaded MediaPipe .task model bundle (gitignored)
├── main.py                     # CLI entry point
├── pyproject.toml              # PEP 621 project metadata and dependencies
└── README.md                   # Project documentation
```

## Requirements

- Linux with Omarchy utilities (`omarchy-audio-output-volume`, `omarchy-brightness-display`, `omarchy-shell`)
- Python 3.11+
- Webcam

## Installation

1. Create and activate a virtual environment, then install the project and its dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

*(Note: The official MediaPipe `hand_landmarker.task` model is automatically downloaded into `models/hand_landmarker.task` on first run if not already present).*

## Usage

- **Development Mode (with real-time camera preview and hand skeleton overlay):**
  ```bash
  gesture-control --preview
  # or: python main.py --preview
  ```
  *(Preview is enabled by default in `config/default.toml`. Press `ESC` or `q` inside the window to exit).*

- **Background / Headless Mode (no GUI window):**
  ```bash
  gesture-control --no-preview
  ```

- **Select a Different Camera Device or Custom Config:**
  ```bash
  gesture-control --camera 1 --config path/to/custom.toml
  ```
