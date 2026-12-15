"""Tests for release packaging helpers, frozen backend discovery, and workflow config."""

from __future__ import annotations

import hashlib
import io
from pathlib import Path
import pkgutil
import stat
import sys
import urllib.request
import zipfile

import pytest

from scripts.build_release import (
    normalize_tag,
    package_windows_zip,
    prepare_linux_appdir,
    read_project_version,
    verify_tag_matches_pyproject,
)
from scripts.download_model import download_and_verify_model
from src.actions.backends.linux import LinuxActionBackend
from src.actions.backends.windows import WindowsActionBackend
from src.config.schema import ActionConfig


def test_backends_discover_builtin_modules_when_pkgutil_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In PyInstaller frozen builds, pkgutil.iter_modules may return empty; backends must still load."""
    monkeypatch.setattr(pkgutil, "iter_modules", lambda _path: [])
    cfg = ActionConfig()

    linux_actions = LinuxActionBackend().build_actions(cfg)
    win_actions = WindowsActionBackend().build_actions(cfg)

    required = {"volume", "play_pause", "brightness", "mic_mute", "workspace", "browser_tab"}
    assert required <= set(linux_actions.keys())
    assert required <= set(win_actions.keys())


def test_version_and_tag_validation(tmp_path: Path) -> None:
    pyproject = tmp_path / "pyproject.toml"
    pyproject.write_text('[project]\nname = "aceno"\nversion = "1.2.3"\n', encoding="utf-8")

    assert read_project_version(pyproject) == "1.2.3"
    assert normalize_tag("1.2.3") == "v1.2.3"
    assert normalize_tag("v1.2.3") == "v1.2.3"
    verify_tag_matches_pyproject("v1.2.3", pyproject)

    with pytest.raises(ValueError, match="does not match"):
        verify_tag_matches_pyproject("v1.2.4", pyproject)

    with pytest.raises(ValueError, match="non-empty"):
        normalize_tag("   ")


def test_download_and_verify_model_reuses_valid_and_replaces_corrupt(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    payload = b"official-model-bytes"
    expected_sha = hashlib.sha256(payload).hexdigest()
    target = tmp_path / "models" / "hand_landmarker.task"
    target.parent.mkdir(parents=True)

    # Corrupt existing file gets replaced via download
    target.write_bytes(b"corrupt-bytes")
    downloads = 0

    def fake_urlopen(_url: str, timeout: float | None = None) -> io.BytesIO:
        nonlocal downloads
        downloads += 1
        return io.BytesIO(payload)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    out = download_and_verify_model(
        target_path=target,
        model_url="https://example.invalid/hand.task",
        expected_sha256=expected_sha,
    )
    assert out == target
    assert target.read_bytes() == payload
    assert downloads == 1

    # Valid existing file skips network completely
    out2 = download_and_verify_model(
        target_path=target,
        model_url="https://example.invalid/hand.task",
        expected_sha256=expected_sha,
    )
    assert out2 == target
    assert downloads == 1


def test_package_windows_zip_and_linux_appdir(tmp_path: Path) -> None:
    # Simulated PyInstaller --onedir bundle
    bundle = tmp_path / "dist" / "aceno"
    (bundle / "_internal" / "models").mkdir(parents=True)
    (bundle / "aceno.exe").write_bytes(b"exe-bytes")
    (bundle / "aceno").write_bytes(b"elf-bytes")
    (bundle / "_internal" / "models" / "hand_landmarker.task").write_bytes(b"model")

    out_dir = tmp_path / "release"
    zip_path = package_windows_zip(bundle, "v1.0.0", out_dir)
    assert zip_path.name == "Aceno-v1.0.0-windows-x64.zip"
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path) as zf:
        names = set(zf.namelist())
    assert "Aceno/aceno.exe" in names
    assert "Aceno/_internal/models/hand_landmarker.task" in names

    appdir = prepare_linux_appdir(bundle, tmp_path / "Aceno.AppDir")
    assert (appdir / "aceno.desktop").is_file()
    assert (appdir / "aceno.png").is_file()
    assert (
        appdir / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "aceno.png"
    ).is_file()
    assert (appdir / "usr" / "bin" / "aceno").is_file()
    assert (appdir / "AppRun").is_file()
    if sys.platform != "win32":
        assert bool((appdir / "AppRun").stat().st_mode & stat.S_IXUSR)


def test_release_workflow_and_spec_exist() -> None:
    root = Path(__file__).resolve().parent.parent
    workflow = root / ".github" / "workflows" / "release.yml"
    spec = root / "scripts" / "aceno.spec"

    assert workflow.is_file()
    assert spec.is_file()
    assert (root / "assets" / "aceno-logo.png").is_file()
    assert (root / "assets" / "aceno-logo.ico").is_file()
    assert (root / "assets" / "aceno-banner.png").is_file()
    assert (root / "src" / "ui" / "web" / "static" / "aceno-logo.png").is_file()

    spec_text = spec.read_text(encoding="utf-8")
    assert "aceno-logo.ico" in spec_text

    wf_text = workflow.read_text(encoding="utf-8")
    assert '"v*"' in wf_text
    assert "ubuntu-latest" in wf_text
    assert "windows-latest" in wf_text
    assert "SHA256SUMS.txt" in wf_text
    assert "softprops/action-gh-release" in wf_text
