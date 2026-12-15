"""Cross-platform release builder producing Windows .zip and Linux .AppImage artifacts."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import tomllib
import urllib.error
import urllib.request
import zipfile

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from scripts.download_model import download_and_verify_model

APPIMAGE_DESKTOP_ENTRY = """\
[Desktop Entry]
Type=Application
Name=Aceno
Comment=Real-time webcam hand gesture control for desktop actions
Exec=aceno
Icon=aceno
Categories=Utility;
Terminal=false
"""

APPIMAGE_APPRUN = """\
#!/usr/bin/env bash
set -euo pipefail
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/bin/aceno" "$@"
"""


def read_project_version(pyproject_path: Path = ROOT_DIR / "pyproject.toml") -> str:
    """Reads `[project].version` from `pyproject.toml`."""
    with pyproject_path.open("rb") as fh:
        data = tomllib.load(fh)
    version = data.get("project", {}).get("version", "")
    if not isinstance(version, str) or not version.strip():
        raise ValueError(f"Missing [project].version in {pyproject_path}")
    return version.strip()


def normalize_tag(raw_version: str) -> str:
    """Normalizes a version string into a `vX.Y.Z` tag label."""
    cleaned = raw_version.strip()
    if not cleaned:
        raise ValueError("Version tag must be non-empty.")
    return cleaned if cleaned.startswith("v") else f"v{cleaned}"


def verify_tag_matches_pyproject(
    tag: str,
    pyproject_path: Path = ROOT_DIR / "pyproject.toml",
) -> None:
    """Ensures a `vX.Y.Z` tag matches `[project].version` in `pyproject.toml`."""
    project_version = read_project_version(pyproject_path)
    expected_tag = f"v{project_version}"
    if normalize_tag(tag) != expected_tag:
        raise ValueError(
            f"Tag '{tag}' does not match pyproject.toml version '{project_version}' "
            f"(expected '{expected_tag}')."
        )


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def smoke_test_binary(executable: Path, *, timeout_sec: float = 15.0) -> None:
    """Runs headless CLI & Web UI smoke checks against a built Aceno binary."""
    if not executable.is_file():
        raise FileNotFoundError(f"Built executable not found: {executable}")

    help_res = subprocess.run(
        [str(executable), "--help"],
        capture_output=True,
        text=True,
        timeout=timeout_sec,
        check=False,
    )
    if help_res.returncode != 0:
        raise RuntimeError(
            f"Smoke test `--help` failed ({help_res.returncode}): {help_res.stderr}"
        )

    port = _find_free_port()
    with tempfile.TemporaryDirectory(prefix="aceno-smoke-") as tmp_dir:
        smoke_env = os.environ.copy()
        smoke_env["XDG_CONFIG_HOME"] = tmp_dir
        smoke_env["XDG_CACHE_HOME"] = tmp_dir
        smoke_env["APPDATA"] = tmp_dir
        smoke_env["LOCALAPPDATA"] = tmp_dir
        proc = subprocess.Popen(
            [
                str(executable),
                "--edit",
                "--no-browser",
                "--port",
                str(port),
            ],
            env=smoke_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        try:
            deadline = time.monotonic() + timeout_sec
            last_error: str | None = None
            state_payload: dict[str, object] | None = None
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    out, err = proc.communicate(timeout=2.0)
                    raise RuntimeError(
                        f"Aceno exited prematurely ({proc.returncode}): "
                        f"{err.decode(errors='replace') or out.decode(errors='replace')}"
                    )
                try:
                    with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/api/state", timeout=1.0
                    ) as resp:
                        if resp.status == 200:
                            state_payload = json.loads(resp.read().decode("utf-8"))
                            break
                except urllib.error.HTTPError as exc:
                    body = exc.read().decode(errors="replace")
                    last_error = f"{exc}: {body}"
                    time.sleep(0.2)
                except Exception as exc:
                    last_error = str(exc)
                    time.sleep(0.2)

            if state_payload is None:
                raise RuntimeError(f"Timed out waiting for Web UI /api/state: {last_error}")

            config_path_str = str(state_payload.get("config_path", ""))
            if not config_path_str or not Path(config_path_str).is_file():
                raise RuntimeError(
                    f"Smoke test failed: auto-generated config file missing ({config_path_str!r})."
                )
            if Path(tmp_dir).resolve() not in Path(config_path_str).resolve().parents:
                raise RuntimeError(
                    f"Smoke test failed: config was not written inside isolated user config dir "
                    f"({config_path_str} not under {tmp_dir})."
                )

            catalog = state_payload.get("catalog", {})
            actions = catalog.get("actions", []) if isinstance(catalog, dict) else []
            if not actions:
                raise RuntimeError("Smoke test failed: Web UI catalog returned 0 actions.")

            with urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2.0) as resp:
                if resp.status != 200 or b"Aceno" not in resp.read():
                    raise RuntimeError("Smoke test failed: Web UI index.html not served properly.")
        finally:
            proc.terminate()
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=5.0)

    print(f"Smoke test passed for {executable}")


def package_windows_zip(bundle_dir: Path, version_tag: str, output_dir: Path) -> Path:
    """Packages a PyInstaller --onedir Windows bundle into a portable .zip archive."""
    output_dir.mkdir(parents=True, exist_ok=True)
    zip_path = output_dir / f"Aceno-{normalize_tag(version_tag)}-windows-x64.zip"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(bundle_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path("Aceno") / file_path.relative_to(bundle_dir)
                zf.write(file_path, arcname=arcname.as_posix())
    print(f"Created Windows portable archive: {zip_path}")
    return zip_path


def prepare_linux_appdir(
    bundle_dir: Path,
    appdir: Path,
    *,
    icon_path: Path = ROOT_DIR / "assets" / "aceno-logo.png",
) -> Path:
    """Assembles a valid Linux AppDir tree from a PyInstaller --onedir bundle."""
    if appdir.exists():
        shutil.rmtree(appdir)

    usr_bin = appdir / "usr" / "bin"
    shutil.copytree(bundle_dir, usr_bin, symlinks=True)

    desktop_file = appdir / "aceno.desktop"
    desktop_file.write_text(APPIMAGE_DESKTOP_ENTRY, encoding="utf-8")

    # Standard AppImage icon locations
    icon_name = f"aceno{icon_path.suffix}"
    size_dir = "scalable" if icon_path.suffix == ".svg" else "256x256"
    shutil.copy2(icon_path, appdir / icon_name)
    icon_dir = appdir / "usr" / "share" / "icons" / "hicolor" / size_dir / "apps"
    icon_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(icon_path, icon_dir / icon_name)

    apprun = appdir / "AppRun"
    apprun.write_text(APPIMAGE_APPRUN, encoding="utf-8")
    apprun.chmod(apprun.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return appdir


def package_linux_appimage(
    bundle_dir: Path,
    version_tag: str,
    output_dir: Path,
    *,
    appimagetool: str = "appimagetool",
) -> Path:
    """Packages a PyInstaller --onedir Linux bundle into a portable .AppImage."""
    tool_path = shutil.which(appimagetool)
    if not tool_path:
        raise RuntimeError(
            f"'{appimagetool}' not found in PATH. Install appimagetool to build .AppImage artifacts."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    appdir = ROOT_DIR / "build" / "Aceno.AppDir"
    prepare_linux_appdir(bundle_dir, appdir)

    appimage_path = output_dir / f"Aceno-{normalize_tag(version_tag)}-linux-x86_64.AppImage"
    env = os.environ.copy()
    env.setdefault("ARCH", "x86_64")
    env.setdefault("APPIMAGE_EXTRACT_AND_RUN", "1")

    subprocess.run(
        [tool_path, str(appdir), str(appimage_path)],
        env=env,
        check=True,
    )
    appimage_path.chmod(
        appimage_path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH
    )
    print(f"Created Linux AppImage: {appimage_path}")
    return appimage_path


def build_release(
    *,
    version_tag: str,
    output_dir: Path,
    skip_smoke_test: bool = False,
) -> Path:
    """Runs model download, PyInstaller build, smoke test, and OS artifact packaging."""
    tag = normalize_tag(version_tag)
    download_and_verify_model()

    spec_path = ROOT_DIR / "scripts" / "aceno.spec"
    subprocess.run(
        [
            sys.executable,
            "-m",
            "PyInstaller",
            "--clean",
            "--noconfirm",
            str(spec_path),
        ],
        cwd=str(ROOT_DIR),
        check=True,
    )

    bundle_dir = ROOT_DIR / "dist" / "aceno"
    exe_name = "aceno.exe" if sys.platform == "win32" else "aceno"
    executable = bundle_dir / exe_name

    if not skip_smoke_test:
        smoke_test_binary(executable)

    if sys.platform == "win32":
        return package_windows_zip(bundle_dir, tag, output_dir)

    if sys.platform.startswith("linux"):
        appimage = package_linux_appimage(bundle_dir, tag, output_dir)
        if not skip_smoke_test:
            env = os.environ.copy()
            env["APPIMAGE_EXTRACT_AND_RUN"] = "1"
            res = subprocess.run(
                [str(appimage), "--help"],
                env=env,
                capture_output=True,
                text=True,
                timeout=30.0,
                check=False,
            )
            if res.returncode != 0:
                raise RuntimeError(
                    f"AppImage smoke test failed ({res.returncode}): {res.stderr}"
                )
            print(f"AppImage smoke test passed: {appimage}")
        return appimage

    raise RuntimeError(f"Unsupported release packaging platform: {sys.platform}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Build standalone Aceno release artifacts (Windows .zip / Linux .AppImage)."
    )
    parser.add_argument(
        "--version",
        default=None,
        help="Version tag (e.g. v1.0.0). Defaults to v<project.version> from pyproject.toml.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=ROOT_DIR / "dist" / "release",
        help="Directory where final release artifacts will be written.",
    )
    parser.add_argument(
        "--skip-smoke-test",
        action="store_true",
        help="Skip running headless smoke tests on the built artifact.",
    )
    parser.add_argument(
        "--check-tag-match",
        action="store_true",
        help="Fail if --version does not match [project].version in pyproject.toml.",
    )
    args = parser.parse_args()

    tag = normalize_tag(args.version or read_project_version())
    if args.check_tag_match:
        verify_tag_matches_pyproject(tag)

    build_release(
        version_tag=tag,
        output_dir=args.output_dir,
        skip_smoke_test=args.skip_smoke_test,
    )


if __name__ == "__main__":
    main()
