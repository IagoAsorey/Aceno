# Manual QA & Hardware Verification Guide

Use this checklist when validating changes that touch **webcam capture, lighting preprocessing, gesture ergonomics, real OS actions, or Web UI visuals**, and before merging `develop` into `main`.

---

## 1. Prerequisites & Automated Check
- [ ] Run the automated test suite first and confirm 100% pass:
  ```bash
  pytest -v
  ```
- [ ] Confirm runtime dependencies are installed in `.venv` (`opencv-python`, `mediapipe`).

## 2. CLI & Editor-Only Mode (`--edit`)
- [ ] Launch editor-only mode:
  ```bash
  aceno --edit --port 8765
  ```
- [ ] Verify the camera LED stays **off** and MediaPipe is **not** initialized.
- [ ] Verify `--no-browser` does not open a browser tab while `http://127.0.0.1:8765` still responds.
- [ ] Verify the sidebar shows **Camera preview unavailable in `--edit` mode** cleanly without console errors.

## 3. Live Camera & Low-Light Preprocessing
- [ ] Launch full mode:
  ```bash
  aceno
  ```
- [ ] Verify first run downloads `models/hand_landmarker.task` (if missing) without stalling and subsequent runs reuse it immediately.
- [ ] Open the collapsible **Camera preview** in the Web UI sidebar:
  - [ ] Preview behaves as a natural mirror (moving right moves right on screen).
  - [ ] Hand skeleton renders cleanly with distinct colors for **Left** (crimson), **Right** (cobalt), and readable HUD labels.
- [ ] Test under **dim room lighting**:
  - [ ] Verify `auto_gamma` and `clahe` brighten the frame enough for stable hand tracking without washing out bright scenes.
- [ ] Test **multi-OS camera backend** (`backend = "auto"` in `config/default.toml`):
  - [ ] Linux opens cleanly via V4L2 without lag.
  - [ ] Windows opens cleanly via DSHOW without long Logitech/USB initialization delays.

## 4. Gesture Ergonomics & False-Positive Checks
- [ ] **`pinch` & `pinch_wheel` / `pinch_swipe`:** triggers crisply on contact, requires clear release before re-triggering, and excludes accidental third-finger pinches.
- [ ] **`pose` & `pose_wheel` / `pose_swipe`:** triggers only after holding exact finger combination (`pose_hold_duration_sec`), ignores back-of-hand, and does not overlap with `pinch` rules.
- [ ] **Fast hand movement & dropout:** brief single-frame tracking glitches do not reset active wheel/swipe anchors prematurely (`dropout_grace_frames`).
- [ ] **Two hands simultaneously:** Right and Left hands track independently without flickering or swapping labels.

## 5. Real OS Actions (`Omarchy / Hyprland` & Future Windows Backend)
- [ ] **Audio & Media:** `volume` (+/- with custom `step`), `volume_mute`, `play_pause`, `media_track` (next/prev).
- [ ] **Display & Mic:** `brightness`, `nightlight_toggle`, `mic_mute`.
- [ ] **Windows & Workspaces:** `workspace` switch, `window_fullscreen`, `window_float`, `window_close`.
- [ ] **Engine Controls:**
  - [ ] `toggle_pause` displays `PAUSED` and blocks all other actions until triggered again (`RESUMED`).
  - [ ] `next_profile` cycles profiles (if `[profiles.*]` configured).

## 6. Web UI UX & Hot-Reload
- [ ] Switch between system **light and dark** themes and confirm contrast and hand colors remain legible.
- [ ] Filter bindings with `All` / `Left` / `Right` / `Both` tabs.
- [ ] Toggle fingers on the interactive SVG hand card and drag/drop a card between hand columns.
- [ ] Adjust `threshold`, `step`, and `invert`; verify **Discard** restores saved state and **Save** immediately hot-reloads active `GestureEngine` bindings without restarting `aceno`.
- [ ] Collapse the Camera preview and verify `/api/video` stream closes cleanly without CPU usage.

## 7. Idle Throttling & Clean Shutdown
- [ ] Keep hands out of frame for `idle_timeout_sec` (default `10s`): confirm CPU drops as loop throttles to `idle_fps`, then wakes up instantly when a hand re-enters frame.
- [ ] Press `Ctrl+C` in the terminal: confirm process exits promptly (< 1s) with no hanging MJPEG threads or unclosed webcam handles.
