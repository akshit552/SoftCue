from __future__ import annotations

import statistics
import threading
import time
from typing import Any

from PySide6.QtCore import QThread, Signal

from .models import Evidence, SessionConfig
from .screen_capture import capture_foreground_window
from .screen_rules import classify_by_rules, classify_goal_title
from .vision import CameraAnalyzer, LocalScreenClassifier, PoseCalibration


def open_camera_capture(cv2: Any, camera_index: int) -> tuple[Any | None, str]:
    """Open a Windows camera using the first backend that exposes the index."""
    attempts = (
        ("DirectShow", cv2.CAP_DSHOW),
        ("Media Foundation", cv2.CAP_MSMF),
    )
    for backend_name, backend in attempts:
        camera = None
        try:
            camera = cv2.VideoCapture(camera_index, backend)
            if camera.isOpened():
                return camera, backend_name
        except Exception:
            pass
        if camera is not None:
            camera.release()
    return None, ""


class CameraWorker(QThread):
    frame_ready = Signal(object)
    evidence_ready = Signal(object)
    status_changed = Signal(str)
    camera_failed = Signal(str)
    calibration_complete = Signal(str, object)

    def __init__(
        self,
        camera_index: int,
        calibration: PoseCalibration,
        parent: Any = None,
    ) -> None:
        super().__init__(parent)
        self.camera_index = camera_index
        self.calibration = calibration
        self._stop_requested = False
        self._monitoring = False
        self._paused = False
        self._latest_jpeg: bytes | None = None
        self._snapshot_lock = threading.Lock()
        self._calibration_label: str | None = None
        self._calibration_until = 0.0
        self._calibration_samples: list[tuple[float, float]] = []

    @property
    def latest_jpeg(self) -> bytes | None:
        with self._snapshot_lock:
            return self._latest_jpeg

    def set_monitoring(self, monitoring: bool) -> None:
        self._monitoring = monitoring

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def begin_calibration(self, label: str, duration: float = 5.0) -> None:
        self._calibration_label = label
        self._calibration_until = time.time() + duration
        self._calibration_samples = []
        self.status_changed.emit(f"Calibrating {label} pose…")

    def shutdown(self) -> None:
        self._stop_requested = True

    def run(self) -> None:
        try:
            import cv2

            camera, camera_backend = open_camera_capture(
                cv2,
                self.camera_index,
            )
            if camera is None:
                self.camera_failed.emit(
                    f"Could not open camera index {self.camera_index} through "
                    "DirectShow or Media Foundation. Close OBS or other camera "
                    "apps, confirm DroidCam is connected, then try again."
                )
                return
            camera.set(cv2.CAP_PROP_FRAME_WIDTH, 640)
            camera.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
            camera.set(cv2.CAP_PROP_FPS, 10)
            analyzer = CameraAnalyzer(self.calibration)
            degraded = [x for x in (analyzer.model_error, analyzer.pose_error) if x]
            self.status_changed.emit(
                f"Camera ready via {camera_backend} · warming up local detection"
                if not degraded
                else f"Camera ready via {camera_backend} · " + " · ".join(degraded)
            )
            last_object_run = 0.0
            object_detection_ready = False
            last_snapshot = 0.0
            consecutive_failures = 0
            while not self._stop_requested:
                ok, frame = camera.read()
                now = time.time()
                if not ok:
                    consecutive_failures += 1
                    if consecutive_failures >= 15:
                        self.camera_failed.emit(
                            "The webcam stopped responding; monitoring was paused."
                        )
                        break
                    self.msleep(100)
                    continue
                consecutive_failures = 0
                self.frame_ready.emit(frame)

                if now - last_snapshot >= 0.5:
                    encoded, buffer = cv2.imencode(
                        ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 84]
                    )
                    if encoded:
                        with self._snapshot_lock:
                            self._latest_jpeg = buffer.tobytes()
                    last_snapshot = now

                should_analyze = (
                    (self._monitoring and not self._paused)
                    or self._calibration_label is not None
                )
                if should_analyze:
                    run_objects = (
                        self._monitoring
                        and not self._paused
                        and now - last_object_run >= 0.5
                    )
                    evidence, pose = analyzer.analyze(frame, now, run_objects)
                    if run_objects:
                        last_object_run = now
                        if not object_detection_ready:
                            object_detection_ready = True
                            self.status_changed.emit("Camera monitoring ready")
                    if self._monitoring and not self._paused:
                        for item in evidence:
                            self.evidence_ready.emit(item)
                    self._collect_calibration(pose, now)
                self.msleep(70)
            analyzer.close()
            camera.release()
        except Exception as exc:
            self.camera_failed.emit(f"Camera worker failed: {exc}")

    def _collect_calibration(
        self, pose: tuple[float, float] | None, now: float
    ) -> None:
        label = self._calibration_label
        if label is None:
            return
        if pose is not None:
            self._calibration_samples.append(pose)
        if now < self._calibration_until:
            return
        result: tuple[float, float] | None = None
        if len(self._calibration_samples) >= 5:
            result = (
                statistics.median(x[0] for x in self._calibration_samples),
                statistics.median(x[1] for x in self._calibration_samples),
            )
        self._calibration_label = None
        self._calibration_samples = []
        self.calibration_complete.emit(label, result)
        self.status_changed.emit("Camera ready")


class ScreenWorker(QThread):
    evidence_ready = Signal(object)
    status_changed = Signal(str)
    capture_failed = Signal(str)

    def __init__(self, config: SessionConfig, parent: Any = None) -> None:
        super().__init__(parent)
        self.config = config
        self._stop_requested = False
        self._paused = False
        self._latest_jpeg: bytes | None = None
        self._snapshot_lock = threading.Lock()
        self._classifier = LocalScreenClassifier()

    @property
    def latest_jpeg(self) -> bytes | None:
        with self._snapshot_lock:
            return self._latest_jpeg

    def set_paused(self, paused: bool) -> None:
        self._paused = paused

    def shutdown(self) -> None:
        self._stop_requested = True

    def run(self) -> None:
        self.status_changed.emit("Screen monitoring ready")
        while not self._stop_requested:
            if self._paused:
                self.msleep(250)
                continue
            capture = capture_foreground_window()
            now = time.time()
            if capture is None:
                self.status_changed.emit("Could not capture the foreground window")
                self.msleep(5000)
                continue
            with self._snapshot_lock:
                self._latest_jpeg = capture.jpeg

            label, reason = classify_by_rules(
                capture.process_name,
                capture.window_title,
                self.config.allow_rules,
                self.config.distraction_rules,
            )
            confidence = 0.95 if label != "uncertain" else 0.0
            if label == "uncertain":
                label, reason = classify_goal_title(
                    self.config.goal, capture.window_title
                )
                confidence = 0.9 if label == "related" else 0.0
            if label == "uncertain":
                label, reason = self._classifier.classify(
                    capture.image,
                    self.config.goal,
                    capture.process_name,
                    capture.window_title,
                )
                confidence = 0.7 if label != "uncertain" else 0.0

            evidence_label = {
                "related": "screen_related",
                "distracting": "screen_distracting",
                "uncertain": "screen_uncertain",
            }[label]
            self.evidence_ready.emit(
                Evidence(now, "screen", evidence_label, confidence, reason)
            )
            if self._classifier.unavailable_reason:
                self.status_changed.emit(self._classifier.unavailable_reason)
            else:
                self.status_changed.emit(
                    f"Screen checked: {capture.process_name} · {label}"
                )
            for _ in range(20):
                if self._stop_requested or self._paused:
                    break
                self.msleep(250)
