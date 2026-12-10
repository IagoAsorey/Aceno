"""Cross-platform path resolution for source checkouts and packaged/frozen builds."""

from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Mapping, Optional

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
DEFAULT_MODEL_FILENAME = "hand_landmarker.task"
APP_NAME_LINUX = "aceno"
APP_NAME_WINDOWS = "Aceno"


def is_frozen() -> bool:
    """Returns True when running from a frozen/packaged executable (e.g. PyInstaller)."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_root() -> Optional[Path]:
    """Returns the packaged bundle data root when frozen, or None in source checkouts."""
    if not is_frozen():
        return None
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return Path(meipass)
    return Path(sys.executable).resolve().parent


def _is_path_writable(target_dir: Path) -> bool:
    """Checks whether `target_dir` (or its closest existing ancestor) is writable."""
    probe = target_dir
    while not probe.exists() and probe != probe.parent:
        probe = probe.parent
    return probe.is_dir() and os.access(probe, os.W_OK)


def get_user_config_dir(
    *,
    platform: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Returns the OS-standard per-user writable configuration directory for Aceno."""
    plat = (platform or sys.platform).lower()
    environ = env if env is not None else os.environ
    home_dir = home if home is not None else Path.home()

    if plat.startswith("win"):
        base = environ.get("APPDATA")
        return (Path(base) if base else home_dir / "AppData" / "Roaming") / APP_NAME_WINDOWS
    if plat == "darwin":
        return home_dir / "Library" / "Application Support" / APP_NAME_WINDOWS

    xdg_config = environ.get("XDG_CONFIG_HOME")
    return (Path(xdg_config) if xdg_config else home_dir / ".config") / APP_NAME_LINUX


def get_user_cache_dir(
    *,
    platform: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
) -> Path:
    """Returns the OS-standard per-user writable cache directory for Aceno."""
    plat = (platform or sys.platform).lower()
    environ = env if env is not None else os.environ
    home_dir = home if home is not None else Path.home()

    if plat.startswith("win"):
        base = environ.get("LOCALAPPDATA")
        return (Path(base) if base else home_dir / "AppData" / "Local") / APP_NAME_WINDOWS
    if plat == "darwin":
        return home_dir / "Library" / "Caches" / APP_NAME_WINDOWS

    xdg_cache = environ.get("XDG_CACHE_HOME")
    return (Path(xdg_cache) if xdg_cache else home_dir / ".cache") / APP_NAME_LINUX


def get_default_config_path(
    *,
    platform: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
    project_root: Optional[Path] = None,
) -> Path:
    """Resolves the default `local.toml` path for source checkouts vs packaged builds."""
    root = project_root if project_root is not None else PROJECT_ROOT
    repo_config = root / "config" / "local.toml"
    if not is_frozen() and _is_path_writable(repo_config.parent):
        return repo_config
    return get_user_config_dir(platform=platform, env=env, home=home) / "local.toml"


def resolve_bundled_model_path(
    filename: str = DEFAULT_MODEL_FILENAME,
) -> Optional[Path]:
    """Returns the bundled MediaPipe model path inside a packaged build if present."""
    if not is_frozen():
        return None

    candidates: list[Path] = []
    bundle_root = get_bundle_root()
    if bundle_root is not None:
        candidates.append(bundle_root / "models" / filename)
        candidates.append(bundle_root / filename)

    exe_dir = Path(sys.executable).resolve().parent
    candidates.append(exe_dir / "models" / filename)

    for candidate in candidates:
        if candidate.is_file() and candidate.stat().st_size > 0:
            return candidate
    return None


def get_default_model_path(
    filename: str = DEFAULT_MODEL_FILENAME,
    *,
    platform: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
    project_root: Optional[Path] = None,
) -> Path:
    """Resolves default model path: bundled release asset -> repo checkout -> user cache."""
    bundled = resolve_bundled_model_path(filename)
    if bundled is not None:
        return bundled

    root = project_root if project_root is not None else PROJECT_ROOT
    repo_model = root / "models" / filename
    if not is_frozen() and (
        (repo_model.is_file() and repo_model.stat().st_size > 0)
        or _is_path_writable(repo_model.parent)
    ):
        return repo_model

    return (
        get_user_cache_dir(platform=platform, env=env, home=home)
        / "models"
        / filename
    )


def resolve_configured_model_path(
    raw_path: str | Path,
    *,
    platform: Optional[str] = None,
    env: Optional[Mapping[str, str]] = None,
    home: Optional[Path] = None,
    project_root: Optional[Path] = None,
) -> Path:
    """Resolves a TOML `detector.model_path` value across source and packaged installs."""
    path = Path(raw_path)
    if path.is_absolute():
        return path

    # In frozen builds, check bundled assets first so default relative paths work offline.
    bundled = resolve_bundled_model_path(path.name)
    if bundled is not None and path.as_posix() in (
        f"models/{path.name}",
        path.name,
    ):
        return bundled

    root = project_root if project_root is not None else PROJECT_ROOT
    repo_candidate = root / path
    if not is_frozen() and (
        (repo_candidate.is_file() and repo_candidate.stat().st_size > 0)
        or _is_path_writable(repo_candidate.parent)
    ):
        return repo_candidate

    return get_user_cache_dir(platform=platform, env=env, home=home) / path


def get_web_static_dir(*, project_root: Optional[Path] = None) -> Path:
    """Resolves the Web UI static assets directory in both source and frozen builds."""
    bundle_root = get_bundle_root()
    if bundle_root is not None:
        for candidate in (
            bundle_root / "src" / "ui" / "web" / "static",
            bundle_root / "ui" / "web" / "static",
            bundle_root / "static",
        ):
            if candidate.is_dir():
                return candidate

    root = project_root if project_root is not None else PROJECT_ROOT
    return root / "src" / "ui" / "web" / "static"
