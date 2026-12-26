from __future__ import annotations

import argparse
import os
import urllib.request
from pathlib import Path

from .paths import model_dir


FACE_LANDMARKER_URL = (
    "https://storage.googleapis.com/mediapipe-models/face_landmarker/"
    "face_landmarker/float16/latest/face_landmarker.task"
)


def download_face_landmarker(target_dir: Path) -> None:
    target = target_dir / "face_landmarker.task"
    if target.exists() and target.stat().st_size > 1_000_000:
        print(f"Face Landmarker already installed: {target}")
        return
    partial = target.with_suffix(".task.part")
    print("Downloading MediaPipe Face Landmarker…")
    urllib.request.urlretrieve(FACE_LANDMARKER_URL, partial)
    partial.replace(target)
    print(f"Installed: {target}")


def download_yolo(target_dir: Path) -> None:
    target = target_dir / "yolo11n.pt"
    if target.exists():
        print(f"YOLO already installed: {target}")
        return
    from ultralytics import YOLO

    print("Downloading YOLO11n…")
    previous = Path.cwd()
    try:
        os.chdir(target_dir)
        YOLO("yolo11n.pt")
    finally:
        os.chdir(previous)
    if not target.exists():
        raise RuntimeError("Ultralytics did not create yolo11n.pt")
    print(f"Installed: {target}")


def download_vlm(target_dir: Path) -> None:
    target = target_dir / "smolvlm2-500m"
    if (target / "config.json").exists() and (target / "model.safetensors").exists():
        print(f"SmolVLM already installed: {target}")
        return
    from huggingface_hub import snapshot_download

    print("Downloading SmolVLM2-500M-Video-Instruct…")
    snapshot_download(
        repo_id="HuggingFaceTB/SmolVLM2-500M-Video-Instruct",
        local_dir=target,
        # The repository also contains many ONNX variants. Transformers only
        # needs the native weights and processor/tokenizer files below.
        allow_patterns=["*.json", "*.txt", "*.safetensors", "README.md"],
        max_workers=2,
    )
    print(f"Installed: {target}")


def main() -> int:
    parser = argparse.ArgumentParser(description="Download SoftCue local models")
    parser.add_argument(
        "--skip-vlm",
        action="store_true",
        help="Install camera detection only and skip local screen understanding",
    )
    args = parser.parse_args()
    target = model_dir()
    download_face_landmarker(target)
    download_yolo(target)
    if not args.skip_vlm:
        download_vlm(target)
    print("Local model setup complete.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
