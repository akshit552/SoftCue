from __future__ import annotations

import contextlib
import math
import os
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .models import Evidence
from .paths import model_dir
from .screen_rules import parse_vlm_label


# MediaPipe's native runtime is noisy at INFO/WARNING level even when operation
# succeeds. These must be set before mediapipe is imported.
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
os.environ.setdefault("ABSL_MIN_LOG_LEVEL", "2")
os.environ.setdefault("HF_HUB_DISABLE_PROGRESS_BARS", "1")
os.environ.setdefault("TRANSFORMERS_NO_ADVISORY_WARNINGS", "1")

GPU_INFERENCE_LOCK = threading.Lock()
NATIVE_LOG_LOCK = threading.Lock()


@contextlib.contextmanager
def _suppress_native_stderr():
    """Silence successful MediaPipe native initialization diagnostics."""
    with NATIVE_LOG_LOCK:
        try:
            sys.stderr.flush()
            stderr_fd = sys.stderr.fileno()
            saved_fd = os.dup(stderr_fd)
            null_fd = os.open(os.devnull, os.O_WRONLY)
            os.dup2(null_fd, stderr_fd)
        except (AttributeError, OSError):
            yield
            return
        try:
            yield
        finally:
            os.dup2(saved_fd, stderr_fd)
            os.close(saved_fd)
            os.close(null_fd)


@dataclass(slots=True)
class PoseCalibration:
    screen: tuple[float, float] | None = None
    notebook: tuple[float, float] | None = None
    tolerance: float = 0.42

    @classmethod
    def from_dict(cls, value: dict[str, Any] | None) -> "PoseCalibration":
        value = value or {}

        def pair(name: str) -> tuple[float, float] | None:
            raw = value.get(name)
            if not isinstance(raw, (list, tuple)) or len(raw) != 2:
                return None
            return float(raw[0]), float(raw[1])

        return cls(
            screen=pair("screen"),
            notebook=pair("notebook"),
            tolerance=float(value.get("tolerance", 0.42)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "screen": list(self.screen) if self.screen else None,
            "notebook": list(self.notebook) if self.notebook else None,
            "tolerance": self.tolerance,
        }

    def is_study_pose(self, pose: tuple[float, float]) -> bool | None:
        centers = [center for center in (self.screen, self.notebook) if center]
        if not centers:
            return None
        distance = min(math.dist(pose, center) for center in centers)
        return distance <= self.tolerance


class CameraAnalyzer:
    """Local webcam analyzer. Heavy dependencies are imported only when used."""

    def __init__(self, calibration: PoseCalibration) -> None:
        self.calibration = calibration
        self.device = "cpu"
        self.model_error: str | None = None
        self.pose_error: str | None = None
        self._detector = None
        self._face_landmarker = None
        self._load_detector()
        self._load_face_mesh()

    def _load_detector(self) -> None:
        weights = model_dir() / "yolo11n.pt"
        if not weights.exists():
            self.model_error = "YOLO weights are missing; run setup.ps1"
            return
        try:
            import torch
            from ultralytics import YOLO

            self.device = "0" if torch.cuda.is_available() else "cpu"
            self._detector = YOLO(str(weights))
        except Exception as exc:  # model/runtime failures are surfaced to the UI
            self.model_error = f"Object detector unavailable: {exc}"

    def _load_face_mesh(self) -> None:
        asset = model_dir() / "face_landmarker.task"
        if not asset.exists():
            self.pose_error = "Face Landmarker model is missing; run setup.ps1"
            return
        try:
            with _suppress_native_stderr():
                import mediapipe as mp
                from mediapipe.tasks import python
                from mediapipe.tasks.python import vision

                options = vision.FaceLandmarkerOptions(
                    base_options=python.BaseOptions(model_asset_path=str(asset)),
                    running_mode=vision.RunningMode.VIDEO,
                    num_faces=1,
                    min_face_detection_confidence=0.5,
                    min_face_presence_confidence=0.5,
                    min_tracking_confidence=0.5,
                )
                self._face_landmarker = (
                    vision.FaceLandmarker.create_from_options(options)
                )
        except Exception as exc:
            self.pose_error = f"Head-pose tracking unavailable: {exc}"

    def close(self) -> None:
        if self._face_landmarker is not None:
            self._face_landmarker.close()

    def analyze(
        self, frame_bgr: Any, timestamp: float, run_objects: bool
    ) -> tuple[list[Evidence], tuple[float, float] | None]:
        evidence: list[Evidence] = []
        face_present, pose = self._analyze_face(frame_bgr)

        if pose is not None:
            study_pose = self.calibration.is_study_pose(pose)
            if study_pose is True:
                evidence.append(
                    Evidence(timestamp, "camera", "study_pose", 0.8, "Study posture")
                )
            elif study_pose is False:
                evidence.append(
                    Evidence(
                        timestamp,
                        "camera",
                        "away",
                        0.7,
                        "Looking outside the calibrated screen and notebook positions",
                    )
                )

        if run_objects:
            person_detected, phone_detected, phone_confidence = self._analyze_objects(
                frame_bgr
            )
            person_present = face_present or person_detected
            evidence.append(
                Evidence(
                    timestamp,
                    "camera",
                    "person_present" if person_present else "person_absent",
                    0.85 if person_present else 0.7,
                    "You are visible at the desk"
                    if person_present
                    else "No person is visible at the desk",
                )
            )
            evidence.append(
                Evidence(
                    timestamp,
                    "camera",
                    "phone_present" if phone_detected else "no_phone",
                    phone_confidence if phone_detected else 0.8,
                    "A phone appears to be in use"
                    if phone_detected
                    else "No phone detected",
                )
            )
        return evidence, pose

    def _analyze_objects(self, frame_bgr: Any) -> tuple[bool, bool, float]:
        if self._detector is None:
            # Face tracking still gives useful presence information. Do not invent
            # phone evidence when the detector is unavailable.
            return False, False, 0.0
        try:
            # Do not share the VLM lock here. SmolVLM uses ~1 GB and YOLO11n is
            # small enough to run concurrently on this 6 GB GPU. Serializing
            # them starved camera evidence whenever screen analysis was active.
            results = self._detector.predict(
                frame_bgr,
                imgsz=640,
                conf=0.32,
                classes=[0, 63, 67, 73],
                device=self.device,
                verbose=False,
            )
            person = False
            phone = False
            phone_confidence = 0.0
            for result in results:
                if result.boxes is None:
                    continue
                for box in result.boxes:
                    class_id = int(box.cls.item())
                    confidence = float(box.conf.item())
                    if class_id == 0:
                        person = True
                    elif class_id == 67:
                        phone = True
                        phone_confidence = max(phone_confidence, confidence)
            return person, phone, phone_confidence
        except Exception as exc:
            self.model_error = f"Object inference failed: {exc}"
            return False, False, 0.0

    def _analyze_face(
        self, frame_bgr: Any
    ) -> tuple[bool, tuple[float, float] | None]:
        if self._face_landmarker is None:
            return False, None
        try:
            import cv2
            import mediapipe as mp

            rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
            image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
            result = self._face_landmarker.detect_for_video(
                image, int(time.monotonic() * 1000)
            )
            if not result.face_landmarks:
                return False, None
            landmarks = result.face_landmarks[0]
            left_eye = landmarks[33]
            right_eye = landmarks[263]
            nose = landmarks[1]
            eye_mid_x = (left_eye.x + right_eye.x) / 2.0
            eye_mid_y = (left_eye.y + right_eye.y) / 2.0
            eye_distance = max(
                math.hypot(right_eye.x - left_eye.x, right_eye.y - left_eye.y),
                1e-4,
            )
            yaw = (nose.x - eye_mid_x) / eye_distance
            pitch = (nose.y - eye_mid_y) / eye_distance
            return True, (yaw, pitch)
        except Exception as exc:
            self.pose_error = f"Head-pose inference failed: {exc}"
            return False, None


class LocalScreenClassifier:
    """Lazy, offline SmolVLM classifier for ambiguous foreground windows."""

    def __init__(self) -> None:
        self.model_path = model_dir() / "smolvlm2-500m"
        self._processor = None
        self._model = None
        self._torch = None
        self.unavailable_reason: str | None = None

    @property
    def is_installed(self) -> bool:
        return (self.model_path / "config.json").exists() and (
            self.model_path / "model.safetensors"
        ).exists()

    def _load(self) -> bool:
        if self._model is not None:
            return True
        if not self.is_installed:
            self.unavailable_reason = "SmolVLM weights are missing; run setup.ps1"
            return False
        try:
            import torch
            from transformers import AutoModelForImageTextToText, AutoProcessor
            from transformers.utils import logging as transformers_logging

            transformers_logging.set_verbosity_error()
            transformers_logging.disable_progress_bar()

            if not torch.cuda.is_available():
                self.unavailable_reason = (
                    "CUDA is unavailable; ambiguous screen analysis is disabled"
                )
                return False
            self._torch = torch
            self._processor = AutoProcessor.from_pretrained(
                self.model_path, local_files_only=True
            )
            self._model = AutoModelForImageTextToText.from_pretrained(
                self.model_path,
                dtype=torch.float16,
                local_files_only=True,
                low_cpu_mem_usage=True,
            ).to("cuda")
            pad_token_id = self._processor.tokenizer.pad_token_id
            if pad_token_id is not None:
                self._model.config.pad_token_id = pad_token_id
                self._model.generation_config.pad_token_id = pad_token_id
            self._model.eval()
            return True
        except Exception as exc:
            self.unavailable_reason = f"Local screen model unavailable: {exc}"
            return False

    def classify(
        self, image: Any, goal: str, process_name: str, window_title: str
    ) -> tuple[str, str]:
        if not self._load():
            return "uncertain", self.unavailable_reason or "Model unavailable"
        assert self._processor is not None
        assert self._model is not None
        assert self._torch is not None

        prompt = (
            "Classify whether the visible computer window is relevant to the stated "
            "study goal. Output exactly one word: related, distracting, or uncertain.\n"
            f"Study goal: {goal}\n"
            f"Application: {process_name}\n"
            f"Window title: {window_title}"
        )
        messages = [
            {
                "role": "user",
                "content": [
                    {"type": "image", "image": image},
                    {"type": "text", "text": prompt},
                ],
            }
        ]
        try:
            with GPU_INFERENCE_LOCK, self._torch.inference_mode():
                inputs = self._processor.apply_chat_template(
                    messages,
                    add_generation_prompt=True,
                    tokenize=True,
                    return_dict=True,
                    processor_kwargs={"return_tensors": "pt"},
                )
                inputs = inputs.to("cuda")
                generated = self._model.generate(
                    **inputs, do_sample=False, max_new_tokens=5
                )
                prompt_length = inputs["input_ids"].shape[1]
                response = self._processor.batch_decode(
                    generated[:, prompt_length:], skip_special_tokens=True
                )[0]
            label = parse_vlm_label(response)
            return label, f"Local screen model: {label}"
        except Exception as exc:
            self.unavailable_reason = f"Local screen inference failed: {exc}"
            return "uncertain", self.unavailable_reason
