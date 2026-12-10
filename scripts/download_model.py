"""Downloads and SHA-256-verifies the MediaPipe hand_landmarker.task model bundle."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from src.config.schema import DEFAULT_MODEL_SHA256, DEFAULT_MODEL_URL
from src.detection.mediapipe import compute_file_sha256, ensure_model_file


def download_and_verify_model(
    target_path: Path = ROOT_DIR / "models" / "hand_landmarker.task",
    model_url: str = DEFAULT_MODEL_URL,
    expected_sha256: str = DEFAULT_MODEL_SHA256,
) -> Path:
    """Ensures the MediaPipe model exists at `target_path` and matches `expected_sha256`."""
    if target_path.is_file() and target_path.stat().st_size > 0:
        actual = compute_file_sha256(target_path)
        if actual.lower() == expected_sha256.strip().lower():
            print(f"Verified existing model: {target_path} ({actual})")
            return target_path
        print(
            f"Existing model checksum mismatch ({actual} != {expected_sha256}); re-downloading...",
            file=sys.stderr,
        )
        target_path.unlink(missing_ok=True)

    path = ensure_model_file(
        target_path,
        model_url,
        expected_sha256=expected_sha256,
    )
    print(f"Verified downloaded model: {path} ({compute_file_sha256(path)})")
    return path


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Download and verify MediaPipe hand_landmarker.task for release builds."
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=ROOT_DIR / "models" / "hand_landmarker.task",
        help="Destination path for hand_landmarker.task.",
    )
    parser.add_argument(
        "--url",
        default=DEFAULT_MODEL_URL,
        help="Download URL for hand_landmarker.task.",
    )
    parser.add_argument(
        "--sha256",
        default=DEFAULT_MODEL_SHA256,
        help="Expected SHA-256 hex digest.",
    )
    args = parser.parse_args()
    download_and_verify_model(
        target_path=args.output,
        model_url=args.url,
        expected_sha256=args.sha256,
    )


if __name__ == "__main__":
    main()
