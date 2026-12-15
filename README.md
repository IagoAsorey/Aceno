<p align="center">
  <img src="assets/aceno-banner.png" alt="Aceno" width="520" />
</p>

<p align="center">
  Control your desktop in real time using webcam hand gestures, with an interactive local Web UI for custom bindings.
</p>

## Features

- **Pinch & Pose Gestures:** Map static taps, rotary wheel motions, and directional swipes independently for left, right, or both hands.
- **Interactive Local Web UI:** Pick fingers visually on hand diagrams, tune gesture sensitivity per rule, and apply changes live without restarting.
- **Cross-Platform Control:** Adjust volume, media playback, screen brightness, microphone mute, workspaces, windows, and browser tabs natively on Windows 10/11 and Linux.
- **Offline Ready:** Bundled releases include everything needed (including the MediaPipe `hand_landmarker.task` model) with zero external setup.

## Download & Quick Start

Download the latest standalone release from [**GitHub Releases**](https://github.com/IagoAsorey/Aceno/releases):

- **Windows:** Download `Aceno-*-windows-x64.zip`, extract it, and run `aceno.exe` *(if SmartScreen warns about an unsigned app, click **More info → Run anyway**)*.
- **Linux:** Download `Aceno-*-linux-x86_64.AppImage`, mark it executable, and run it:
  ```bash
  chmod +x Aceno-*-linux-x86_64.AppImage
  ./Aceno-*-linux-x86_64.AppImage
  ```

On first launch, Aceno automatically creates a starter configuration with ready-to-use gestures and opens the local Web UI so you can view your camera and customize any binding.

## Requirements

- A webcam
- **Windows 10 / 11:** Works out of the box (no extra tools required).
- **Linux:** Standard desktop utilities depending on your setup (auto-detected):
  - Audio & microphone: `wpctl` (PipeWire), `pactl` (PulseAudio), or `amixer` (ALSA)
  - Media playback: `playerctl` or D-Bus MPRIS (`gdbus` / `dbus-send`)
  - Brightness: `brightnessctl`, `light`, or `busctl`
  - Workspaces, windows & tabs: `hyprctl` (Hyprland) and `wtype`

## Run from Source

Requires **Python 3.11+**:

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
aceno
```

### Useful Options

- `aceno --edit` — Open the Web UI to edit bindings without starting the camera.
- `aceno --no-browser` — Start silently without opening a browser tab automatically (`http://127.0.0.1:8765`).
- `aceno --camera <index>` — Select a specific webcam device index.
- `aceno --port <port>` — Change the local Web UI port (default: `8765`).
