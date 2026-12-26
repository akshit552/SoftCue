from __future__ import annotations

import ctypes
import math
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from PySide6.QtCore import QRectF, Qt, QTimer
from PySide6.QtGui import (
    QAction,
    QColor,
    QCloseEvent,
    QIcon,
    QImage,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QSystemTrayIcon,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .models import DistractionEvent, Evidence, SessionConfig
from .state_machine import DistractionStateMachine, TemporalRules
from .storage import DataStore
from .vision import PoseCalibration
from .workers import CameraWorker, ScreenWorker


def _split_rules(text: str) -> list[str]:
    return [line.strip() for line in text.splitlines() if line.strip()]


class DonutProgress(QWidget):
    """Compact circular progress display with the remaining time at its center."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._value = 0
        self._maximum = 1000
        self._phase = "ready"
        self.setFixedSize(250, 250)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(34, 34, 34, 34)
        self.time_label = QLabel("30:00")
        self.time_label.setObjectName("timer")
        self.time_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(self.time_label)

    def setValue(self, value: int) -> None:
        bounded = max(0, min(int(value), self._maximum))
        if bounded != self._value:
            self._value = bounded
            self.update()

    def value(self) -> int:
        return self._value

    def setPhase(self, phase: str) -> None:
        if phase != self._phase:
            self._phase = phase
            self.update()

    def paintEvent(self, event: object) -> None:
        del event
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        side = min(self.width(), self.height()) - 24
        ring = QRectF(
            (self.width() - side) / 2,
            (self.height() - side) / 2,
            side,
            side,
        )

        track_pen = QPen(QColor(63, 76, 108, 185), 14)
        track_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(track_pen)
        painter.drawArc(ring, 0, 360 * 16)

        colors = {
            "focus": QColor("#7AD8B6"),
            "break": QColor("#F5A65B"),
            "ready": QColor("#8FA8FF"),
        }
        progress_pen = QPen(colors.get(self._phase, colors["ready"]), 14)
        progress_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        painter.setPen(progress_pen)
        span = -int((self._value / self._maximum) * 360 * 16)
        if span:
            painter.drawArc(ring, 90 * 16, span)


class CalibrationDialog(QDialog):
    def __init__(
        self,
        worker: CameraWorker,
        calibration: PoseCalibration,
        save_callback: Any,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.worker = worker
        self.calibration = calibration
        self.save_callback = save_callback
        self.setWindowTitle("Guided study-pose calibration")
        self.setMinimumWidth(470)

        layout = QVBoxLayout(self)
        title = QLabel("Teach SoftCue your two normal study positions")
        title.setObjectName("dialogTitle")
        layout.addWidget(title)
        self.instructions = QLabel(
            "1. Sit normally and look at your lecture on the laptop.\n"
            "2. Keep that position for five seconds while it is captured."
        )
        self.instructions.setWordWrap(True)
        layout.addWidget(self.instructions)

        self.screen_button = QPushButton("Capture screen-looking pose")
        self.notebook_button = QPushButton("Capture notebook-writing pose")
        self.notebook_button.setEnabled(self.calibration.screen is not None)
        self.screen_status = QLabel(
            "✓ Saved" if self.calibration.screen else "Not captured"
        )
        self.notebook_status = QLabel(
            "✓ Saved" if self.calibration.notebook else "Not captured"
        )

        grid = QGridLayout()
        grid.addWidget(self.screen_button, 0, 0)
        grid.addWidget(self.screen_status, 0, 1)
        grid.addWidget(self.notebook_button, 1, 0)
        grid.addWidget(self.notebook_status, 1, 1)
        layout.addLayout(grid)

        self.tip = QLabel(
            "Only head-position numbers are saved from calibration—no calibration "
            "images are retained."
        )
        self.tip.setObjectName("muted")
        self.tip.setWordWrap(True)
        layout.addWidget(self.tip)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self.screen_button.clicked.connect(lambda: self._capture("screen"))
        self.notebook_button.clicked.connect(lambda: self._capture("notebook"))
        self.worker.calibration_complete.connect(self._finished)

    def _capture(self, label: str) -> None:
        if label == "screen":
            self.instructions.setText(
                "Look naturally at the laptop screen and hold still for five seconds…"
            )
            self.screen_status.setText("Capturing…")
        else:
            self.instructions.setText(
                "Look down and write naturally in your notebook for five seconds…"
            )
            self.notebook_status.setText("Capturing…")
        self.screen_button.setEnabled(False)
        self.notebook_button.setEnabled(False)
        self.worker.begin_calibration(label, 5.0)

    def _finished(self, label: str, pose: object) -> None:
        if pose is None:
            QMessageBox.warning(
                self,
                "Calibration not captured",
                "Your face was not tracked consistently. Improve the lighting and try again.",
            )
            if label == "screen":
                self.screen_status.setText("Try again")
            else:
                self.notebook_status.setText("Try again")
        else:
            pair = tuple(pose)  # type: ignore[arg-type]
            if label == "screen":
                self.calibration.screen = (float(pair[0]), float(pair[1]))
                self.screen_status.setText("✓ Saved")
                self.instructions.setText(
                    "Now look down and write naturally in your notebook."
                )
            else:
                self.calibration.notebook = (float(pair[0]), float(pair[1]))
                self.notebook_status.setText("✓ Saved")
                self.instructions.setText(
                    "Calibration complete. Both lecture watching and notebook writing "
                    "will count as study positions."
                )
            self.save_callback()
        self.screen_button.setEnabled(True)
        self.notebook_button.setEnabled(self.calibration.screen is not None)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("SoftCue")
        self.resize(1180, 820)
        self.store = DataStore()
        self.store.purge_expired(7)
        self.calibration = PoseCalibration.from_dict(
            self.store.load_setting("calibration", {})
        )
        self.state_machine = DistractionStateMachine()
        self.camera_worker: CameraWorker | None = None
        self.screen_worker: ScreenWorker | None = None
        self.session_id: str | None = None
        self.current_config: SessionConfig | None = None
        self.session_active = False
        self.session_paused = False
        self.elapsed_seconds = 0
        self.phase_elapsed_seconds = 0
        self.completed_focus_rounds = 0
        self.current_phase = "focus"
        self.break_seconds_total = 0
        self.distracted_seconds = 0.0
        self._active_distraction_started_at: float | None = None
        self._exiting = False
        self._shutdown_done = False
        self._wts_registered = False
        self._selected_event: DistractionEvent | None = None
        self._loading_preferences = True

        self._build_ui()
        self._build_tray()
        self._load_preferences()
        self._loading_preferences = False
        self.preference_save_timer = QTimer(self)
        self.preference_save_timer.setSingleShot(True)
        self.preference_save_timer.setInterval(400)
        self.preference_save_timer.timeout.connect(
            lambda: self._save_preferences(show_message=False)
        )
        self._connect_preference_autosave()
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self._timer_tick)
        self.cleanup_timer = QTimer(self)
        self.cleanup_timer.setInterval(60 * 60 * 1000)
        self.cleanup_timer.timeout.connect(lambda: self.store.purge_expired(7))
        self.cleanup_timer.start()
        self.refresh_events()
        self.refresh_history()
        self._update_controls()

    def _build_ui(self) -> None:
        self.tabs = QTabWidget()
        self.dashboard_page = self._build_dashboard()
        self.history_page = self._build_history()
        self.camera_page = self._build_camera()
        self.review_page = self._build_review()
        self.settings_page = self._build_settings()
        self.tabs.addTab(self.dashboard_page, "Study session")
        self.tabs.addTab(self.history_page, "History")
        self.tabs.addTab(self.camera_page, "Camera")
        self.tabs.addTab(self.review_page, "Event review")
        self.tabs.addTab(self.settings_page, "Settings")
        self.view_camera_button.clicked.connect(
            lambda: self.tabs.setCurrentWidget(self.camera_page)
        )
        self.edit_timer_button.clicked.connect(self._open_timer_settings)
        self.tabs.currentChanged.connect(self._tab_changed)
        self.setCentralWidget(self.tabs)

    def _tab_changed(self, index: int) -> None:
        page = self.tabs.widget(index)
        if page is self.history_page:
            self.refresh_history()
        elif page is self.review_page:
            self.refresh_events()
        elif page is self.camera_page and not self.session_active:
            self.preview.setPixmap(QPixmap())
            self.preview.setText("Camera is off")

    def _open_timer_settings(self) -> None:
        self.tabs.setCurrentWidget(self.settings_page)
        QTimer.singleShot(
            0,
            lambda: self.settings_scroll.ensureWidgetVisible(
                self.pomodoro_settings_box,
                0,
                12,
            ),
        )

    @staticmethod
    def _apply_lofi_page_style(page: QWidget, object_name: str) -> None:
        page.setObjectName(object_name)
        background = (
            Path(__file__).resolve().parent / "assets" / "lofi-study-bg.png"
        ).as_posix()
        page.setStyleSheet(
            f"""
            QWidget#{object_name} {{
                border-image: url("{background}") 0 0 0 0 stretch stretch;
            }}
            QWidget#{object_name} QGroupBox {{
                color: #e8edf8;
                background-color: rgba(13, 20, 39, 218);
                border: 1px solid rgba(127, 143, 180, 95);
            }}
            QWidget#{object_name} QGroupBox::title {{
                color: #dfe7f7;
            }}
            QWidget#{object_name} QLabel,
            QWidget#{object_name} QCheckBox {{
                color: #e7edf9;
            }}
            QWidget#{object_name} QLineEdit,
            QWidget#{object_name} QSpinBox,
            QWidget#{object_name} QComboBox,
            QWidget#{object_name} QPlainTextEdit {{
                color: #f3f6fc;
                background-color: rgba(23, 33, 58, 235);
                border: 1px solid rgba(151, 165, 197, 125);
            }}
            QWidget#{object_name} QLineEdit:focus,
            QWidget#{object_name} QSpinBox:focus,
            QWidget#{object_name} QComboBox:focus,
            QWidget#{object_name} QPlainTextEdit:focus {{
                border: 2px solid #8b86ff;
            }}
            QWidget#{object_name} QComboBox QAbstractItemView {{
                color: #f3f6fc;
                background-color: #17213a;
                selection-color: #ffffff;
                selection-background-color: #665cf6;
            }}
            QWidget#{object_name} QPushButton {{
                color: #edf1fb;
                background-color: rgba(40, 52, 83, 235);
                border: 1px solid rgba(151, 165, 197, 105);
            }}
            QWidget#{object_name} QPushButton:hover {{
                background-color: rgba(56, 70, 108, 245);
            }}
            QWidget#{object_name} QPushButton:disabled {{
                color: #77839b;
                background-color: rgba(28, 37, 59, 210);
                border-color: rgba(91, 103, 131, 90);
            }}
            QWidget#{object_name} #primaryButton {{
                color: #ffffff;
                background-color: #665cf6;
                border-color: #7c74ff;
            }}
            QWidget#{object_name} #primaryButton:hover {{
                background-color: #756cf9;
            }}
            QWidget#{object_name} QPushButton#dangerButton {{
                color: #ffd9df;
                background-color: rgba(80, 37, 53, 235);
                border-color: rgba(168, 79, 104, 175);
            }}
            QWidget#{object_name} QPushButton#dangerButton:hover {{
                color: #ffffff;
                background-color: rgba(111, 46, 67, 245);
            }}
            QWidget#{object_name} #heroCard {{
                background-color: rgba(10, 16, 33, 235);
                border: 1px solid rgba(118, 133, 173, 90);
            }}
            QWidget#{object_name} #statusBanner {{
                color: #dce5f7;
                background-color: rgba(17, 25, 47, 220);
                border: 1px solid rgba(118, 133, 173, 90);
            }}
            QWidget#{object_name} #timerCard {{
                background-color: rgba(9, 15, 30, 232);
                border: 1px solid rgba(127, 143, 180, 95);
                border-radius: 11px;
            }}
            QWidget#{object_name} #glassCard,
            QWidget#{object_name} #monitoringCard {{
                background-color: rgba(13, 20, 39, 218);
                border: 1px solid rgba(127, 143, 180, 95);
                border-radius: 11px;
            }}
            QWidget#{object_name} #sectionTitle {{
                color: #ffffff;
                font-size: 12pt;
                font-weight: 700;
            }}
            QWidget#{object_name} #timer {{
                color: #ffffff;
            }}
            QWidget#{object_name} #roundLabel {{
                color: #bdc8de;
            }}
            QWidget#{object_name} #phaseBadge {{
                color: #d7d3ff;
                background-color: rgba(79, 70, 176, 105);
                border: 1px solid rgba(151, 143, 255, 145);
            }}
            QWidget#{object_name} #phaseBadge[phase="focus"] {{
                color: #baf4dc;
                background-color: rgba(34, 112, 83, 105);
                border-color: rgba(94, 211, 164, 135);
            }}
            QWidget#{object_name} #phaseBadge[phase="break"] {{
                color: #ffe7a6;
                background-color: rgba(139, 96, 25, 110);
                border-color: rgba(232, 182, 83, 140);
            }}
            QWidget#{object_name} QProgressBar {{
                background-color: rgba(83, 96, 126, 115);
            }}
            QWidget#{object_name} QProgressBar::chunk {{
                background-color: #7b72ff;
            }}
            QWidget#{object_name} #monitoringBadge {{
                color: #c9c5ff;
                background-color: rgba(83, 72, 181, 85);
                border: 1px solid rgba(145, 136, 255, 105);
                border-radius: 10px;
                padding: 6px 10px;
                font-size: 9pt;
                font-weight: 750;
            }}
            QWidget#{object_name} #monitoringCopy {{
                color: #c1cbdd;
            }}
            QWidget#{object_name} #presenceSignal,
            QWidget#{object_name} #phoneSignal,
            QWidget#{object_name} #attentionSignal {{
                color: #dce5f5;
                background-color: rgba(25, 36, 62, 230);
                border: 1px solid rgba(116, 132, 168, 90);
            }}
            QWidget#{object_name} #historyTitle {{
                color: #ffffff;
            }}
            QWidget#{object_name} #headerSubtitleLight {{
                color: #b9c4dc;
            }}
            QWidget#{object_name} #historyMetricCard {{
                background-color: rgba(13, 20, 39, 224);
                border: 1px solid rgba(127, 143, 180, 90);
            }}
            QWidget#{object_name} #historyMetricValue {{
                color: #ffffff;
            }}
            QWidget#{object_name} #historyMetricLabel {{
                color: #aebad0;
            }}
            QWidget#{object_name} #historyNote {{
                color: #bdc8dc;
                background-color: rgba(14, 22, 42, 225);
                border: 1px solid rgba(118, 133, 173, 85);
            }}
            QWidget#{object_name} QTableWidget {{
                color: #e7edf9;
                background-color: rgba(12, 19, 37, 238);
                alternate-background-color: rgba(21, 31, 56, 238);
                border: 1px solid rgba(115, 130, 166, 105);
                gridline-color: rgba(73, 89, 124, 115);
                selection-color: #ffffff;
                selection-background-color: rgba(78, 73, 168, 235);
            }}
            QWidget#{object_name} QHeaderView::section {{
                color: #dce5f7;
                background-color: rgba(29, 41, 70, 245);
                border-right: 1px solid rgba(83, 100, 137, 130);
                border-bottom: 1px solid rgba(83, 100, 137, 130);
            }}
            QWidget#{object_name} QTableCornerButton::section {{
                background-color: rgba(29, 41, 70, 245);
                border-right: 1px solid rgba(83, 100, 137, 130);
                border-bottom: 1px solid rgba(83, 100, 137, 130);
            }}
            QWidget#{object_name} QScrollArea {{
                background-color: transparent;
                border: 0;
            }}
            """
        )

    def _build_dashboard(self) -> QWidget:
        page = QWidget()
        self._apply_lofi_page_style(page, "dashboardPage")
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(8)

        hero = QFrame()
        hero.setObjectName("heroCard")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(18, 12, 18, 12)
        heading = QVBoxLayout()
        title = QLabel("Make this block count.")
        title.setObjectName("headerTitle")
        subtitle = QLabel(
            "A private Pomodoro timer with gentle, local distraction check-ins."
        )
        subtitle.setObjectName("headerSubtitle")
        subtitle.setSizePolicy(
            QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred
        )
        heading.addWidget(title)
        heading.addWidget(subtitle)
        hero_layout.addLayout(heading, 1)
        privacy_pill = QLabel("●  LOCAL & PRIVATE")
        privacy_pill.setObjectName("privacyPill")
        privacy_pill.setFixedHeight(42)
        hero_layout.addWidget(privacy_pill)
        root.addWidget(hero)

        self.status_banner = QLabel("Idle · camera and screen capture are off")
        self.status_banner.setObjectName("statusBanner")
        self.status_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status_banner.setFixedHeight(40)
        root.addWidget(self.status_banner)

        goal_card = QFrame()
        goal_card.setObjectName("glassCard")
        goal_layout = QVBoxLayout(goal_card)
        goal_layout.setContentsMargins(18, 12, 18, 14)
        goal_layout.setSpacing(7)
        goal_title = QLabel("What are you studying?")
        goal_title.setObjectName("sectionTitle")
        self.goal_input = QLineEdit()
        self.goal_input.setPlaceholderText(
            "Example: Watch calculus lecture and take notebook notes"
        )
        goal_layout.addWidget(goal_title)
        goal_layout.addWidget(self.goal_input)
        root.addWidget(goal_card)

        focus_area = QHBoxLayout()
        focus_area.setSpacing(10)
        timer_box = QFrame()
        timer_box.setObjectName("timerCard")
        timer_layout = QVBoxLayout(timer_box)
        timer_layout.setContentsMargins(24, 14, 24, 18)
        timer_layout.setSpacing(7)
        timer_header = QHBoxLayout()
        timer_title = QLabel("Pomodoro")
        timer_title.setObjectName("sectionTitle")
        self.edit_timer_button = QPushButton("Edit timer settings")
        self.edit_timer_button.setMinimumHeight(34)
        timer_header.addWidget(timer_title)
        timer_header.addStretch(1)
        timer_header.addWidget(self.edit_timer_button)
        timer_layout.addLayout(timer_header)
        self.phase_badge = QLabel("READY")
        self.phase_badge.setObjectName("phaseBadge")
        self.phase_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.phase_badge.setFixedHeight(28)
        self.phase_progress = DonutProgress()
        self.timer_label = self.phase_progress.time_label
        self.round_label = QLabel("4 focus rounds planned")
        self.round_label.setObjectName("roundLabel")
        self.round_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.session_summary = QLabel("No active session")
        self.session_summary.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.session_summary.setWordWrap(True)
        self.session_summary.hide()
        self.timer_hint = QLabel(
            "Monitoring runs during focus and automatically pauses on breaks."
        )
        self.timer_hint.setObjectName("muted")
        self.timer_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.timer_hint.setWordWrap(True)
        self.timer_hint.hide()
        self.skip_break_button = QPushButton("Skip break")
        self.skip_break_button.clicked.connect(self._skip_break)
        self.skip_break_button.hide()
        timer_layout.addWidget(
            self.phase_badge, alignment=Qt.AlignmentFlag.AlignHCenter
        )
        timer_layout.addWidget(
            self.phase_progress,
            alignment=Qt.AlignmentFlag.AlignHCenter,
        )
        timer_layout.addWidget(self.round_label)
        controls = QHBoxLayout()
        self.start_button = QPushButton("Start Pomodoro")
        self.start_button.setObjectName("primaryButton")
        self.start_button.setMinimumWidth(160)
        self.start_button.setMinimumHeight(42)
        self.pause_button = QPushButton("Pause")
        self.pause_button.setMinimumHeight(42)
        self.stop_button = QPushButton("Stop")
        self.stop_button.setMinimumHeight(42)
        self.start_button.clicked.connect(self.start_session)
        self.pause_button.clicked.connect(self.toggle_pause)
        self.stop_button.clicked.connect(self.stop_session)
        controls.addStretch(1)
        controls.addWidget(self.start_button)
        controls.addWidget(self.pause_button)
        controls.addWidget(self.stop_button)
        controls.addStretch(1)
        timer_layout.addWidget(
            self.skip_break_button, alignment=Qt.AlignmentFlag.AlignHCenter
        )
        timer_layout.addLayout(controls)
        focus_area.addWidget(timer_box, 3)

        monitoring_box = QFrame()
        monitoring_box.setObjectName("monitoringCard")
        monitoring_layout = QVBoxLayout(monitoring_box)
        monitoring_layout.setContentsMargins(22, 14, 22, 18)
        monitoring_layout.setSpacing(10)
        monitoring_title = QLabel("Monitoring")
        monitoring_title.setObjectName("sectionTitle")
        monitoring_layout.addWidget(monitoring_title)
        self.monitoring_badge = QLabel("PREVIEW HIDDEN")
        self.monitoring_badge.setObjectName("monitoringBadge")
        self.monitoring_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.monitoring_state_label = QLabel(
            "Camera and screen analysis begin only when a focus session starts."
        )
        self.monitoring_state_label.setObjectName("monitoringCopy")
        self.monitoring_state_label.setWordWrap(True)
        self.monitoring_state_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        privacy_note = QLabel(
            "The live image is rendered only on the Camera tab. "
            "No continuous video is saved."
        )
        privacy_note.setObjectName("monitoringCopy")
        privacy_note.setWordWrap(True)
        privacy_note.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.view_camera_button = QPushButton("Open camera and calibration")
        monitoring_layout.addStretch(1)
        monitoring_layout.addWidget(
            self.monitoring_badge, alignment=Qt.AlignmentFlag.AlignHCenter
        )
        monitoring_layout.addWidget(self.monitoring_state_label)
        monitoring_layout.addWidget(privacy_note)
        monitoring_layout.addWidget(self.view_camera_button)
        monitoring_layout.addStretch(1)
        focus_area.addWidget(monitoring_box, 2)
        root.addLayout(focus_area, 1)
        return page

    def _build_camera(self) -> QWidget:
        page = QWidget()
        self._apply_lofi_page_style(page, "cameraPage")
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(8)

        hero = QFrame()
        hero.setObjectName("heroCard")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(18, 12, 18, 12)
        heading = QVBoxLayout()
        title = QLabel("Camera, when you need it.")
        title.setObjectName("headerTitle")
        subtitle = QLabel(
            "Check your framing, detection signals, and study-pose calibration."
        )
        subtitle.setObjectName("headerSubtitle")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        hero_layout.addLayout(heading, 1)
        privacy_pill = QLabel("●  LOCAL PREVIEW")
        privacy_pill.setObjectName("privacyPill")
        privacy_pill.setFixedHeight(42)
        hero_layout.addWidget(privacy_pill)
        root.addWidget(hero)

        self.camera_page_banner = QLabel(
            "The camera stays off until a focus session or calibration starts."
        )
        self.camera_page_banner.setObjectName("statusBanner")
        self.camera_page_banner.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.camera_page_banner.setFixedHeight(40)
        root.addWidget(self.camera_page_banner)

        content = QHBoxLayout()
        content.setSpacing(10)
        preview_box = QGroupBox("Live preview")
        preview_layout = QVBoxLayout(preview_box)
        self.preview = QLabel("Camera is off")
        self.preview.setMinimumSize(620, 340)
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setObjectName("preview")
        preview_layout.addWidget(self.preview)
        camera_signals = QHBoxLayout()
        self.presence_signal = QLabel("Presence: starts with a session")
        self.presence_signal.setObjectName("presenceSignal")
        self.phone_signal = QLabel("Phone: starts with a session")
        self.phone_signal.setObjectName("phoneSignal")
        self.attention_signal = QLabel("Attention: calibrate for pose checks")
        self.attention_signal.setObjectName("attentionSignal")
        for signal_label in (
            self.presence_signal,
            self.phone_signal,
            self.attention_signal,
        ):
            signal_label.setFixedHeight(38)
            signal_label.setSizePolicy(
                QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed
            )
            signal_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            camera_signals.addWidget(signal_label)
        preview_layout.addLayout(camera_signals)
        content.addWidget(preview_box, 3)

        side = QVBoxLayout()
        calibration_box = QGroupBox("Hybrid study calibration")
        calibration_layout = QVBoxLayout(calibration_box)
        self.calibration_status = QLabel()
        self.calibration_status.setWordWrap(True)
        self.calibrate_button = QPushButton("Calibrate screen + notebook poses")
        self.calibrate_button.clicked.connect(self.open_calibration)
        calibration_layout.addWidget(self.calibration_status)
        calibration_layout.addWidget(self.calibrate_button)
        side.addWidget(calibration_box)

        privacy_box = QGroupBox("Camera privacy")
        privacy_layout = QVBoxLayout(privacy_box)
        privacy_copy = QLabel(
            "Preview frames stay in memory. Encrypted webcam evidence is written "
            "only when an alert fires, then removed after seven days."
        )
        privacy_copy.setWordWrap(True)
        privacy_layout.addWidget(privacy_copy)
        side.addWidget(privacy_box)
        side.addStretch(1)
        content.addLayout(side, 2)
        root.addLayout(content, 1)
        self._update_calibration_status()
        return page

    def _build_history(self) -> QWidget:
        page = QWidget()
        self._apply_lofi_page_style(page, "historyPage")
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(10)

        hero = QFrame()
        hero.setObjectName("heroCard")
        header = QHBoxLayout(hero)
        header.setContentsMargins(18, 12, 18, 12)
        heading = QVBoxLayout()
        title = QLabel("See where your focus went.")
        title.setObjectName("headerTitle")
        subtitle = QLabel(
            "Compare focused, distracted, and break time across your local sessions."
        )
        subtitle.setObjectName("headerSubtitle")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        header.addLayout(heading)
        header.addStretch(1)
        self.history_range_combo = QComboBox()
        self.history_range_combo.addItem("Today", "today")
        self.history_range_combo.addItem("Last 7 days", "week")
        self.history_range_combo.addItem("Last 30 days", "month")
        self.history_range_combo.addItem("All time", "all")
        self.history_range_combo.setMinimumWidth(150)
        self.history_range_combo.currentIndexChanged.connect(
            lambda _index: self.refresh_history()
        )
        refresh = QPushButton("Refresh")
        refresh.clicked.connect(self.refresh_history)
        header.addWidget(self.history_range_combo)
        header.addWidget(refresh)
        root.addWidget(hero)

        metrics = QHBoxLayout()
        study_card, self.history_study_value = self._history_metric_card(
            "STUDIED", "0 min"
        )
        distraction_card, self.history_distraction_value = (
            self._history_metric_card("DISTRACTED", "0 min")
        )
        rate_card, self.history_rate_value = self._history_metric_card(
            "FOCUS RATE", "—"
        )
        sessions_card, self.history_sessions_value = (
            self._history_metric_card("TRACKED SESSIONS", "0")
        )
        metrics.addWidget(study_card)
        metrics.addWidget(distraction_card)
        metrics.addWidget(rate_card)
        metrics.addWidget(sessions_card)
        root.addLayout(metrics)

        self.history_table = QTableWidget(0, 8)
        self.history_table.setHorizontalHeaderLabels(
            [
                "Started",
                "Goal",
                "Studied",
                "Distracted",
                "Break",
                "Focus rate",
                "Rounds",
                "Status",
            ]
        )
        self.history_table.setAlternatingRowColors(True)
        self.history_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.history_table.setEditTriggers(
            QTableWidget.EditTrigger.NoEditTriggers
        )
        history_header = self.history_table.horizontalHeader()
        history_header.setSectionResizeMode(
            1, QHeaderView.ResizeMode.Stretch
        )
        for column in (2, 3, 4, 5, 6):
            history_header.setSectionResizeMode(
                column, QHeaderView.ResizeMode.ResizeToContents
            )
        root.addWidget(self.history_table, 1)

        explanation = QLabel(
            "Distracted time includes only sustained periods that reached an "
            "alert threshold. Brief or uncertain detections are excluded. "
            "Sessions from before History was added are marked Not tracked."
        )
        explanation.setObjectName("historyNote")
        explanation.setWordWrap(True)
        root.addWidget(explanation)
        return page

    @staticmethod
    def _history_metric_card(title: str, value: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("historyMetricCard")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(16, 14, 16, 14)
        value_label = QLabel(value)
        value_label.setObjectName("historyMetricValue")
        title_label = QLabel(title)
        title_label.setObjectName("historyMetricLabel")
        layout.addWidget(value_label)
        layout.addWidget(title_label)
        return card, value_label

    def _build_review(self) -> QWidget:
        page = QWidget()
        self._apply_lofi_page_style(page, "reviewPage")
        root = QVBoxLayout(page)
        root.setContentsMargins(16, 10, 16, 10)
        root.setSpacing(10)

        hero = QFrame()
        hero.setObjectName("heroCard")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(18, 12, 18, 12)
        heading = QVBoxLayout()
        title = QLabel("Review your check-ins.")
        title.setObjectName("headerTitle")
        subtitle = QLabel(
            "Keep useful evidence, correct false alarms, or remove anything you do not need."
        )
        subtitle.setObjectName("headerSubtitle")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        hero_layout.addLayout(heading, 1)
        privacy_pill = QLabel("●  ENCRYPTED LOCALLY")
        privacy_pill.setObjectName("privacyPill")
        privacy_pill.setFixedHeight(42)
        hero_layout.addWidget(privacy_pill)
        root.addWidget(hero)

        self.events_table = QTableWidget(0, 4)
        self.events_table.setHorizontalHeaderLabels(
            ["When", "Type", "Reason", "Review"]
        )
        self.events_table.setAlternatingRowColors(True)
        self.events_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )
        self.events_table.setSelectionBehavior(
            QTableWidget.SelectionBehavior.SelectRows
        )
        self.events_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.events_table.itemSelectionChanged.connect(self._event_selected)
        root.addWidget(self.events_table, 2)

        previews = QHBoxLayout()
        self.event_webcam = self._event_preview_label("Webcam evidence")
        self.event_screen = self._event_preview_label("Screen evidence")
        previews.addWidget(self.event_webcam)
        previews.addWidget(self.event_screen)
        root.addLayout(previews, 2)

        buttons = QHBoxLayout()
        correct = QPushButton("Mark correct")
        false_alarm = QPushButton("Mark false alarm")
        delete = QPushButton("Delete event")
        clear = QPushButton("Clear all local history")
        delete.setObjectName("dangerButton")
        clear.setObjectName("dangerButton")
        correct.clicked.connect(lambda: self._review_selected("correct"))
        false_alarm.clicked.connect(lambda: self._review_selected("false_alarm"))
        delete.clicked.connect(self._delete_selected)
        clear.clicked.connect(self._clear_all)
        buttons.addWidget(correct)
        buttons.addWidget(false_alarm)
        buttons.addWidget(delete)
        buttons.addStretch(1)
        buttons.addWidget(clear)
        root.addLayout(buttons)
        return page

    @staticmethod
    def _event_preview_label(text: str) -> QLabel:
        label = QLabel(text)
        label.setMinimumSize(380, 220)
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        label.setObjectName("preview")
        return label

    def _build_settings(self) -> QWidget:
        content = QWidget()
        content.setObjectName("settingsContent")
        content.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        root = QVBoxLayout(content)
        root.setContentsMargins(16, 10, 16, 14)
        root.setSpacing(10)

        hero = QFrame()
        hero.setObjectName("heroCard")
        hero_layout = QHBoxLayout(hero)
        hero_layout.setContentsMargins(18, 12, 18, 12)
        heading = QVBoxLayout()
        title = QLabel("Tune SoftCue.")
        title.setObjectName("headerTitle")
        subtitle = QLabel(
            "Adjust detection timing, foreground rules, and privacy preferences."
        )
        subtitle.setObjectName("headerSubtitle")
        heading.addWidget(title)
        heading.addWidget(subtitle)
        hero_layout.addLayout(heading, 1)
        local_pill = QLabel("●  SAVED LOCALLY")
        local_pill.setObjectName("privacyPill")
        local_pill.setFixedHeight(42)
        hero_layout.addWidget(local_pill)
        root.addWidget(hero)

        self.pomodoro_settings_box = QGroupBox("Pomodoro defaults")
        pomodoro_form = QFormLayout(self.pomodoro_settings_box)
        self.timer_preset_combo = QComboBox()
        self.timer_preset_combo.addItem("Custom", "custom")
        self.timer_preset_combo.addItem("Classic · 25 / 5", "classic")
        self.timer_preset_combo.addItem("Deep work · 50 / 10", "deep")
        self.timer_preset_combo.addItem("Quick start · 15 / 3", "quick")
        self.duration_spin = QSpinBox()
        self.duration_spin.setRange(5, 240)
        self.duration_spin.setSuffix(" minutes")
        self.duration_spin.setValue(30)
        self.break_spin = QSpinBox()
        self.break_spin.setRange(1, 60)
        self.break_spin.setSuffix(" minutes")
        self.break_spin.setValue(5)
        self.pomodoro_rounds_spin = QSpinBox()
        self.pomodoro_rounds_spin.setRange(1, 12)
        self.pomodoro_rounds_spin.setSuffix(" rounds")
        self.pomodoro_rounds_spin.setValue(4)
        self.auto_start_phases_checkbox = QCheckBox(
            "Automatically start each next focus or break phase"
        )
        self.auto_start_phases_checkbox.setChecked(True)
        pomodoro_form.addRow("Preset", self.timer_preset_combo)
        pomodoro_form.addRow("Focus length", self.duration_spin)
        pomodoro_form.addRow("Break length", self.break_spin)
        pomodoro_form.addRow("Focus rounds", self.pomodoro_rounds_spin)
        pomodoro_form.addRow("", self.auto_start_phases_checkbox)
        root.addWidget(self.pomodoro_settings_box)

        behavior = QGroupBox("Detection behavior")
        form = QFormLayout(behavior)
        self.sensitivity_combo = QComboBox()
        self.sensitivity_combo.addItems(["Gentle", "Balanced", "Strict"])
        apply_preset = QPushButton("Apply preset")
        apply_preset.clicked.connect(self._apply_sensitivity_preset)
        preset_widget = QWidget()
        preset_layout = QHBoxLayout(preset_widget)
        preset_layout.setContentsMargins(0, 0, 0, 0)
        preset_layout.addWidget(self.sensitivity_combo, 1)
        preset_layout.addWidget(apply_preset)
        self.camera_index_spin = QSpinBox()
        self.camera_index_spin.setRange(0, 8)
        self.sound_checkbox = QCheckBox("Play a gentle sound with notifications")
        self.sound_checkbox.setChecked(True)
        self.distraction_notifications_checkbox = QCheckBox(
            "Show distraction check-in notifications "
            "(tracking and history stay on)"
        )
        self.distraction_notifications_checkbox.setChecked(True)
        self.screen_checkbox = QCheckBox(
            "Analyze the active laptop window locally"
        )
        self.screen_checkbox.setChecked(True)
        form.addRow("Sensitivity preset", preset_widget)
        form.addRow("Camera index (auto backend)", self.camera_index_spin)
        form.addRow("", self.screen_checkbox)
        form.addRow("", self.distraction_notifications_checkbox)
        form.addRow("", self.sound_checkbox)
        root.addWidget(behavior)

        delays = QGroupBox("Alert delays")
        delays_form = QFormLayout(delays)
        self.phone_delay_spin = self._delay_spin(3, 120, 8)
        self.absence_delay_spin = self._delay_spin(3, 180, 12)
        self.away_delay_spin = self._delay_spin(5, 300, 20)
        self.screen_delay_spin = self._delay_spin(5, 300, 20)
        self.cooldown_spin = self._delay_spin(10, 600, 90)
        for spin in (
            self.phone_delay_spin,
            self.absence_delay_spin,
            self.away_delay_spin,
            self.screen_delay_spin,
            self.cooldown_spin,
        ):
            spin.valueChanged.connect(self._alert_delays_changed)
        delays_form.addRow("Phone visible", self.phone_delay_spin)
        delays_form.addRow("Out of camera frame", self.absence_delay_spin)
        delays_form.addRow("Looking away", self.away_delay_spin)
        delays_form.addRow("Unrelated screen activity", self.screen_delay_spin)
        delays_form.addRow("Repeat-alert cooldown", self.cooldown_spin)
        root.addWidget(delays)

        rules_box = QGroupBox("Foreground app/title rules (one keyword per line)")
        rules_layout = QGridLayout(rules_box)
        rules_layout.addWidget(QLabel("Always allow"), 0, 0)
        rules_layout.addWidget(QLabel("Treat as distracting"), 0, 1)
        self.allow_rules_edit = QPlainTextEdit()
        self.allow_rules_edit.setPlaceholderText("zoom.exe\ncalculus lecture")
        self.distraction_rules_edit = QPlainTextEdit()
        self.distraction_rules_edit.setPlaceholderText("instagram\nreddit\ngame.exe")
        rules_layout.addWidget(self.allow_rules_edit, 1, 0)
        rules_layout.addWidget(self.distraction_rules_edit, 1, 1)
        root.addWidget(rules_box, 1)

        privacy = QGroupBox("Privacy")
        privacy_layout = QVBoxLayout(privacy)
        privacy_copy = QLabel(
            "• Analysis is local and models are loaded with offline-only settings.\n"
            "• Only the foreground application window is sampled.\n"
            "• Camera and screen images are saved only when an alert fires.\n"
            "• Saved evidence is encrypted to this Windows account and deleted "
            "after seven days.\n"
            "• SoftCue does not identify faces or train on your images."
        )
        privacy_copy.setWordWrap(True)
        privacy_layout.addWidget(privacy_copy)
        root.addWidget(privacy)

        buttons = QHBoxLayout()
        exit_button = QPushButton("Exit SoftCue")
        exit_button.setObjectName("dangerButton")
        exit_button.clicked.connect(self._exit_app)
        save = QPushButton("Save settings")
        save.setObjectName("primaryButton")
        save.clicked.connect(lambda: self._save_preferences(show_message=True))
        buttons.addWidget(exit_button)
        buttons.addStretch(1)
        buttons.addWidget(save)
        root.addLayout(buttons)

        page = QWidget()
        self._apply_lofi_page_style(page, "settingsPage")
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        scroll.viewport().setAttribute(
            Qt.WidgetAttribute.WA_TranslucentBackground, True
        )
        scroll.setStyleSheet(
            "QScrollArea { background: transparent; border: 0; }"
            "QScrollArea > QWidget > QWidget { background: transparent; }"
        )
        scroll.setWidget(content)
        self.settings_scroll = scroll
        outer.addWidget(scroll)
        return page

    @staticmethod
    def _delay_spin(minimum: int, maximum: int, value: int) -> QSpinBox:
        spin = QSpinBox()
        spin.setRange(minimum, maximum)
        spin.setValue(value)
        spin.setSuffix(" seconds")
        return spin

    def _build_tray(self) -> None:
        icon_path = Path(__file__).resolve().parent / "assets" / "softcue_icon.png"
        if icon_path.exists():
            icon = QIcon(str(icon_path))
        else:
            icon = self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon)
        self.setWindowIcon(icon)
        self.tray = QSystemTrayIcon(icon, self)
        self.tray.setToolTip("SoftCue · idle")
        menu = QMenu()
        show_action = QAction("Show SoftCue", self)
        self.tray_pause_action = QAction("Pause", self)
        exit_action = QAction("Exit", self)
        show_action.triggered.connect(self._show_window)
        self.tray_pause_action.triggered.connect(self.toggle_pause)
        exit_action.triggered.connect(self._exit_app)
        menu.addAction(show_action)
        menu.addAction(self.tray_pause_action)
        menu.addSeparator()
        menu.addAction(exit_action)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(
            lambda reason: self._show_window()
            if reason == QSystemTrayIcon.ActivationReason.DoubleClick
            else None
        )
        self.tray.show()

    def _load_preferences(self) -> None:
        previous_session = self.store.load_last_session_config()
        saved_preferences = self.store.load_setting("preferences", {})
        value = {**previous_session, **saved_preferences}
        self.goal_input.setText(str(value.get("goal", "")))
        self.duration_spin.setValue(int(value.get("duration_minutes", 30)))
        self.break_spin.setValue(int(value.get("break_minutes", 5)))
        self.pomodoro_rounds_spin.setValue(
            int(value.get("pomodoro_rounds", 4))
        )
        self.auto_start_phases_checkbox.setChecked(
            bool(value.get("auto_start_phases", True))
        )
        timer_preset = str(value.get("timer_preset", "")).casefold()
        if not timer_preset:
            timer_preset = {
                (25, 5): "classic",
                (50, 10): "deep",
                (15, 3): "quick",
            }.get(
                (self.duration_spin.value(), self.break_spin.value()),
                "custom",
            )
        timer_preset_index = self.timer_preset_combo.findData(timer_preset)
        self.timer_preset_combo.setCurrentIndex(max(timer_preset_index, 0))
        self.screen_checkbox.setChecked(bool(value.get("screen_monitoring", True)))
        self.distraction_notifications_checkbox.setChecked(
            bool(value.get("distraction_notifications", True))
        )
        self.camera_index_spin.setValue(int(value.get("camera_index", 0)))
        sensitivity = str(value.get("sensitivity", "balanced")).capitalize()
        index = self.sensitivity_combo.findText(sensitivity)
        self.sensitivity_combo.setCurrentIndex(max(index, 0))
        preset = TemporalRules.for_sensitivity(
            self.sensitivity_combo.currentText().casefold()  # type: ignore[arg-type]
        )
        self.phone_delay_spin.setValue(
            int(value.get("phone_alert_seconds", preset.phone_seconds))
        )
        self.absence_delay_spin.setValue(
            int(value.get("absence_alert_seconds", preset.absence_seconds))
        )
        self.away_delay_spin.setValue(
            int(value.get("away_alert_seconds", preset.away_seconds))
        )
        self.screen_delay_spin.setValue(
            int(value.get("screen_alert_seconds", preset.screen_seconds))
        )
        self.cooldown_spin.setValue(
            int(value.get("cooldown_seconds", preset.cooldown_seconds))
        )
        self.sound_checkbox.setChecked(bool(value.get("sound", True)))
        self.allow_rules_edit.setPlainText("\n".join(value.get("allow_rules", [])))
        self.distraction_rules_edit.setPlainText(
            "\n".join(value.get("distraction_rules", []))
        )
        self._update_timer_display()

    def _connect_preference_autosave(self) -> None:
        self.goal_input.textChanged.connect(self._queue_preference_save)
        self.duration_spin.valueChanged.connect(self._queue_preference_save)
        self.duration_spin.valueChanged.connect(self._timer_lengths_changed)
        self.break_spin.valueChanged.connect(self._queue_preference_save)
        self.break_spin.valueChanged.connect(self._timer_lengths_changed)
        self.pomodoro_rounds_spin.valueChanged.connect(
            self._queue_preference_save
        )
        self.pomodoro_rounds_spin.valueChanged.connect(
            lambda _value: self._update_timer_display()
        )
        self.auto_start_phases_checkbox.toggled.connect(
            self._queue_preference_save
        )
        self.timer_preset_combo.currentIndexChanged.connect(
            self._pomodoro_preset_changed
        )
        self.timer_preset_combo.currentIndexChanged.connect(
            self._queue_preference_save
        )
        self.screen_checkbox.toggled.connect(self._queue_preference_save)
        self.screen_checkbox.toggled.connect(self._update_monitoring_card)
        self.distraction_notifications_checkbox.toggled.connect(
            self._queue_preference_save
        )
        self.sensitivity_combo.currentIndexChanged.connect(
            self._queue_preference_save
        )
        self.camera_index_spin.valueChanged.connect(self._queue_preference_save)
        self.sound_checkbox.toggled.connect(self._queue_preference_save)
        self.allow_rules_edit.textChanged.connect(self._queue_preference_save)
        self.distraction_rules_edit.textChanged.connect(
            self._queue_preference_save
        )

    def _queue_preference_save(self, *_args: object) -> None:
        if not self._loading_preferences:
            self.preference_save_timer.start()

    def _pomodoro_preset_changed(self, _index: int) -> None:
        if self._loading_preferences:
            return
        values = {
            "classic": (25, 5),
            "deep": (50, 10),
            "quick": (15, 3),
        }.get(str(self.timer_preset_combo.currentData()))
        if values is None:
            return
        self._loading_preferences = True
        try:
            self.duration_spin.setValue(values[0])
            self.break_spin.setValue(values[1])
        finally:
            self._loading_preferences = False
        self._update_timer_display()
        self._queue_preference_save()

    def _timer_lengths_changed(self, _value: int) -> None:
        if self._loading_preferences:
            return
        preset = {
            (25, 5): "classic",
            (50, 10): "deep",
            (15, 3): "quick",
        }.get(
            (self.duration_spin.value(), self.break_spin.value()),
            "custom",
        )
        index = self.timer_preset_combo.findData(preset)
        if index >= 0 and index != self.timer_preset_combo.currentIndex():
            self._loading_preferences = True
            try:
                self.timer_preset_combo.setCurrentIndex(index)
            finally:
                self._loading_preferences = False
        self._update_timer_display()

    def _save_preferences(self, show_message: bool = True) -> None:
        self._sync_current_config_from_controls()
        self.store.save_setting(
            "preferences",
            {
                "goal": self.goal_input.text().strip(),
                "duration_minutes": self.duration_spin.value(),
                "break_minutes": self.break_spin.value(),
                "pomodoro_rounds": self.pomodoro_rounds_spin.value(),
                "auto_start_phases": self.auto_start_phases_checkbox.isChecked(),
                "timer_preset": str(self.timer_preset_combo.currentData()),
                "screen_monitoring": self.screen_checkbox.isChecked(),
                "distraction_notifications": (
                    self.distraction_notifications_checkbox.isChecked()
                ),
                "camera_index": self.camera_index_spin.value(),
                "sensitivity": self.sensitivity_combo.currentText().casefold(),
                "phone_alert_seconds": self.phone_delay_spin.value(),
                "absence_alert_seconds": self.absence_delay_spin.value(),
                "away_alert_seconds": self.away_delay_spin.value(),
                "screen_alert_seconds": self.screen_delay_spin.value(),
                "cooldown_seconds": self.cooldown_spin.value(),
                "sound": self.sound_checkbox.isChecked(),
                "allow_rules": _split_rules(self.allow_rules_edit.toPlainText()),
                "distraction_rules": _split_rules(
                    self.distraction_rules_edit.toPlainText()
                ),
            },
        )
        if show_message and self.isVisible():
            self.statusBar().showMessage(
                "Settings saved locally · alert delays apply immediately",
                3500,
            )

    def _sync_current_config_from_controls(self) -> None:
        config = self.current_config
        if config is None:
            return
        config.goal = self.goal_input.text().strip()
        config.duration_minutes = self.duration_spin.value()
        config.break_minutes = self.break_spin.value()
        config.pomodoro_rounds = self.pomodoro_rounds_spin.value()
        config.auto_start_phases = self.auto_start_phases_checkbox.isChecked()
        config.timer_preset = str(self.timer_preset_combo.currentData())
        config.camera_index = self.camera_index_spin.value()
        config.sensitivity = self.sensitivity_combo.currentText().casefold()  # type: ignore[assignment]
        config.screen_monitoring = self.screen_checkbox.isChecked()
        config.distraction_notifications = (
            self.distraction_notifications_checkbox.isChecked()
        )
        config.phone_alert_seconds = self.phone_delay_spin.value()
        config.absence_alert_seconds = self.absence_delay_spin.value()
        config.away_alert_seconds = self.away_delay_spin.value()
        config.screen_alert_seconds = self.screen_delay_spin.value()
        config.cooldown_seconds = self.cooldown_spin.value()
        config.allow_rules = _split_rules(self.allow_rules_edit.toPlainText())
        config.distraction_rules = _split_rules(
            self.distraction_rules_edit.toPlainText()
        )
        if self.session_id:
            self.store.update_session_config(self.session_id, config)

    def _rules_from_delay_controls(self) -> TemporalRules:
        return TemporalRules(
            phone_seconds=self.phone_delay_spin.value(),
            absence_seconds=self.absence_delay_spin.value(),
            away_seconds=self.away_delay_spin.value(),
            screen_seconds=self.screen_delay_spin.value(),
            cooldown_seconds=self.cooldown_spin.value(),
        )

    def _alert_delays_changed(self, _value: int | None = None) -> None:
        if self._loading_preferences:
            return
        rules = self._rules_from_delay_controls()
        self.state_machine.rules = rules
        self._save_preferences(show_message=False)
        if self.isVisible():
            message = (
                "Alert delays updated for the active session"
                if self.session_active
                else "Alert delays saved"
            )
            self.statusBar().showMessage(message, 2500)

    def _apply_sensitivity_preset(self) -> None:
        rules = TemporalRules.for_sensitivity(
            self.sensitivity_combo.currentText().casefold()  # type: ignore[arg-type]
        )
        was_loading = self._loading_preferences
        self._loading_preferences = True
        try:
            self.phone_delay_spin.setValue(int(rules.phone_seconds))
            self.absence_delay_spin.setValue(int(rules.absence_seconds))
            self.away_delay_spin.setValue(int(rules.away_seconds))
            self.screen_delay_spin.setValue(int(rules.screen_seconds))
            self.cooldown_spin.setValue(int(rules.cooldown_seconds))
        finally:
            self._loading_preferences = was_loading
        if not was_loading:
            self._alert_delays_changed()

    def _save_calibration(self) -> None:
        self.store.save_setting("calibration", self.calibration.to_dict())
        self._update_calibration_status()

    def _update_calibration_status(self) -> None:
        screen = "✓ screen" if self.calibration.screen else "○ screen"
        notebook = "✓ notebook" if self.calibration.notebook else "○ notebook"
        self.calibration_status.setText(f"{screen}    {notebook}")

    def _ensure_camera(self) -> CameraWorker:
        if self.camera_worker and self.camera_worker.isRunning():
            return self.camera_worker
        worker = CameraWorker(
            self.camera_index_spin.value(), self.calibration, self
        )
        worker.frame_ready.connect(self._show_camera_frame)
        worker.evidence_ready.connect(self._handle_evidence)
        worker.status_changed.connect(self._camera_status)
        worker.camera_failed.connect(self._camera_failed)
        worker.finished.connect(self._camera_finished)
        self.camera_worker = worker
        self.preview.setText("Starting camera…")
        self.camera_page_banner.setText("Starting the local camera…")
        worker.start()
        return worker

    def open_calibration(self) -> None:
        if self.session_active:
            QMessageBox.information(
                self, "Session active", "Pause or stop the session before calibrating."
            )
            return
        worker = self._ensure_camera()
        worker.set_monitoring(False)
        dialog = CalibrationDialog(
            worker, self.calibration, self._save_calibration, self
        )
        dialog.exec()
        if not self.session_active:
            self._stop_camera_worker()

    def _build_config(self) -> SessionConfig:
        return SessionConfig(
            goal=self.goal_input.text().strip(),
            duration_minutes=self.duration_spin.value(),
            break_minutes=self.break_spin.value(),
            pomodoro_rounds=self.pomodoro_rounds_spin.value(),
            auto_start_phases=self.auto_start_phases_checkbox.isChecked(),
            timer_preset=str(self.timer_preset_combo.currentData()),
            camera_index=self.camera_index_spin.value(),
            sensitivity=self.sensitivity_combo.currentText().casefold(),  # type: ignore[arg-type]
            screen_monitoring=self.screen_checkbox.isChecked(),
            distraction_notifications=(
                self.distraction_notifications_checkbox.isChecked()
            ),
            phone_alert_seconds=self.phone_delay_spin.value(),
            absence_alert_seconds=self.absence_delay_spin.value(),
            away_alert_seconds=self.away_delay_spin.value(),
            screen_alert_seconds=self.screen_delay_spin.value(),
            cooldown_seconds=self.cooldown_spin.value(),
            allow_rules=_split_rules(self.allow_rules_edit.toPlainText()),
            distraction_rules=_split_rules(
                self.distraction_rules_edit.toPlainText()
            ),
        )

    def start_session(self) -> None:
        if self.session_active:
            return
        config = self._build_config()
        if not config.goal:
            QMessageBox.warning(
                self,
                "Study goal required",
                "Enter a short goal so local screen analysis knows what is relevant.",
            )
            self.goal_input.setFocus()
            return
        if not self.calibration.screen or not self.calibration.notebook:
            answer = QMessageBox.question(
                self,
                "Calibrate study positions?",
                "Screen and notebook calibration is incomplete. Calibrate now for "
                "head-direction alerts?\n\nYou can continue without it; phone and "
                "absence detection will still work.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.Yes,
            )
            if answer == QMessageBox.StandardButton.Yes:
                self.open_calibration()
                return

        self._save_preferences(show_message=False)
        self.state_machine.reset(self._rules_from_delay_controls())
        self.session_id = self.store.start_session(config)
        self.current_config = config
        self.session_active = True
        self.session_paused = False
        self.elapsed_seconds = 0
        self.phase_elapsed_seconds = 0
        self.completed_focus_rounds = 0
        self.current_phase = "focus"
        self.break_seconds_total = 0
        self.distracted_seconds = 0.0
        self._active_distraction_started_at = None

        camera = self._ensure_camera()
        camera.set_monitoring(True)
        if config.screen_monitoring:
            self.screen_worker = ScreenWorker(config, self)
            self.screen_worker.evidence_ready.connect(self._handle_evidence)
            self.screen_worker.status_changed.connect(self._screen_status)
            self.screen_worker.capture_failed.connect(self._screen_failed)
            self.screen_worker.start()

        self._apply_analysis_state()
        self.timer.start()
        self.status_banner.setText("Monitoring · camera and local analysis are active")
        self.session_summary.setText(f"Studying: {config.goal}")
        self.presence_signal.setText("Presence: warming up…")
        self.phone_signal.setText("Phone: warming up…")
        self.attention_signal.setText("Attention: warming up…")
        self.tray.setToolTip("SoftCue · monitoring")
        self._update_controls()
        self._update_timer_display()

    def toggle_pause(self) -> None:
        if not self.session_active:
            return
        self._set_paused(not self.session_paused)

    def _set_paused(self, paused: bool, reason: str | None = None) -> None:
        if not self.session_active:
            return
        if paused and not self.session_paused:
            now = time.time()
            self._update_distraction_tracking(now)
            self._finish_distraction_interval(now)
        self.session_paused = paused
        self._apply_analysis_state()
        self._persist_session_progress()
        if paused:
            phase_name = "break" if self.current_phase == "break" else "focus"
            self.status_banner.setText(
                f"Paused · {reason}"
                if reason
                else f"Paused · {phase_name} timer is stopped"
            )
            self.tray.setToolTip("SoftCue · paused")
            self.presence_signal.setText("Presence: paused")
            self.phone_signal.setText("Phone: paused")
            self.attention_signal.setText("Attention: paused")
        elif self.current_phase == "break":
            self.status_banner.setText(
                "Break time · distraction monitoring is paused"
            )
            self.tray.setToolTip("SoftCue · break")
            self.presence_signal.setText("Presence: break · analysis paused")
            self.phone_signal.setText("Phone: break · analysis paused")
            self.attention_signal.setText("Attention: break · analysis paused")
        else:
            self.status_banner.setText(
                "Monitoring · camera and local analysis are active"
            )
            self.tray.setToolTip("SoftCue · monitoring")
            self.presence_signal.setText("Presence: resuming…")
            self.phone_signal.setText("Phone: resuming…")
            self.attention_signal.setText("Attention: resuming…")
        self._update_controls()
        self._update_timer_display()

    def _apply_analysis_state(self) -> None:
        analyzing = (
            self.session_active
            and not self.session_paused
            and self.current_phase == "focus"
        )
        self.state_machine.set_paused(not analyzing)
        if self.camera_worker:
            self.camera_worker.set_paused(not analyzing)
        if self.screen_worker:
            self.screen_worker.set_paused(not analyzing)

    def stop_session(self, completed: bool = False) -> None:
        if not self.session_active:
            return
        now = time.time()
        self._update_distraction_tracking(now)
        self._finish_distraction_interval(now)
        self._persist_session_progress()
        rounds_completed = self.completed_focus_rounds
        if self.session_id:
            status = "completed" if completed else "stopped"
            self.store.end_session(self.session_id, status=status)
        self.timer.stop()
        self.state_machine.set_paused(True)
        self.session_active = False
        self.session_paused = False
        self.session_id = None
        self.current_config = None
        self._stop_screen_worker()
        self._stop_camera_worker()
        self.status_banner.setText("Idle · camera and screen capture are off")
        if completed:
            self.session_summary.setText(
                f"Pomodoro complete · {rounds_completed} rounds · "
                f"{self.elapsed_seconds // 60} focused minutes"
            )
        else:
            self.session_summary.setText(
                f"Session ended · {rounds_completed} completed rounds · "
                f"{self.elapsed_seconds // 60} focused minutes"
            )
        self.tray.setToolTip("SoftCue · idle")
        self.preview.setPixmap(QPixmap())
        self.preview.setText("Camera is off")
        self.presence_signal.setText("Presence: starts with a session")
        self.phone_signal.setText("Phone: starts with a session")
        self.attention_signal.setText("Attention: calibrate for pose checks")
        self.current_phase = "focus"
        self.phase_elapsed_seconds = 0
        self.completed_focus_rounds = 0
        self.break_seconds_total = 0
        self.distracted_seconds = 0.0
        self._active_distraction_started_at = None
        self._update_controls()
        self._update_timer_display()
        self.refresh_history()
        self.refresh_events()

    def _stop_camera_worker(self) -> None:
        worker = self.camera_worker
        if worker is None:
            return
        worker.set_monitoring(False)
        worker.shutdown()
        if not worker.wait(15000):
            worker.requestInterruption()
        self.camera_worker = None

    def _stop_screen_worker(self) -> None:
        worker = self.screen_worker
        if worker is None:
            return
        worker.shutdown()
        if not worker.wait(20000):
            worker.requestInterruption()
        self.screen_worker = None

    def _timer_tick(self) -> None:
        if self.session_active and not self.session_paused:
            self.phase_elapsed_seconds += 1
            if self.current_phase == "focus":
                self.elapsed_seconds += 1
                self._update_distraction_tracking(time.time())
            else:
                self.break_seconds_total += 1
            if (
                self.elapsed_seconds + self.break_seconds_total
            ) % 10 == 0:
                self._persist_session_progress()
            if self.phase_elapsed_seconds >= self._phase_total_seconds():
                self._advance_pomodoro_phase()
                return
        self._update_timer_display()

    def _update_distraction_tracking(self, now: float) -> None:
        if (
            not self.session_active
            or self.session_paused
            or self.current_phase != "focus"
        ):
            self._finish_distraction_interval(now)
            return
        sustained_since = self.state_machine.active_distraction_started_at(now)
        if sustained_since is not None:
            if self._active_distraction_started_at is None:
                self._active_distraction_started_at = sustained_since
        else:
            self._finish_distraction_interval(now)

    def _finish_distraction_interval(self, now: float) -> None:
        started_at = self._active_distraction_started_at
        if started_at is None:
            return
        self.distracted_seconds += max(0.0, now - started_at)
        self._active_distraction_started_at = None

    def _effective_distracted_seconds(self, now: float | None = None) -> float:
        total = self.distracted_seconds
        if self._active_distraction_started_at is not None:
            current = now if now is not None else time.time()
            total += max(0.0, current - self._active_distraction_started_at)
        return min(float(self.elapsed_seconds), max(0.0, total))

    def _persist_session_progress(self) -> None:
        if not self.session_id:
            return
        distracted = self._effective_distracted_seconds()
        studied = max(0.0, float(self.elapsed_seconds) - distracted)
        self.store.update_session_progress(
            self.session_id,
            study_seconds=studied,
            distracted_seconds=distracted,
            break_seconds=float(self.break_seconds_total),
            completed_rounds=self.completed_focus_rounds,
        )

    def _phase_total_seconds(self) -> int:
        minutes = (
            self.break_spin.value()
            if self.current_phase == "break"
            else self.duration_spin.value()
        )
        return max(1, minutes * 60)

    def _update_timer_display(self) -> None:
        total = self._phase_total_seconds()
        elapsed = min(self.phase_elapsed_seconds, total) if self.session_active else 0
        remaining = max(0, total - elapsed)
        self.timer_label.setText(f"{remaining // 60:02d}:{remaining % 60:02d}")
        self.phase_progress.setValue(int((elapsed / total) * 1000))

        if not self.session_active:
            badge = "READY"
            phase_style = "ready"
            round_text = (
                f"{self.pomodoro_rounds_spin.value()} focus rounds planned"
            )
        elif self.current_phase == "break":
            badge = "BREAK PAUSED" if self.session_paused else "BREAK"
            phase_style = "break"
            round_text = (
                f"Round {self.completed_focus_rounds} of "
                f"{self.pomodoro_rounds_spin.value()} complete"
            )
        else:
            badge = "FOCUS PAUSED" if self.session_paused else "FOCUS"
            phase_style = "focus"
            current_round = min(
                self.completed_focus_rounds + 1,
                self.pomodoro_rounds_spin.value(),
            )
            round_text = (
                f"Round {current_round} of {self.pomodoro_rounds_spin.value()}"
            )
        self.phase_badge.setText(badge)
        self.phase_badge.setProperty("phase", phase_style)
        self.phase_badge.style().unpolish(self.phase_badge)
        self.phase_badge.style().polish(self.phase_badge)
        self.phase_progress.setPhase(phase_style)
        self.round_label.setText(round_text)
        self.skip_break_button.setVisible(
            self.session_active and self.current_phase == "break"
        )

    def _advance_pomodoro_phase(self) -> None:
        if not self.session_active:
            return
        if self.current_phase == "focus":
            now = time.time()
            self._update_distraction_tracking(now)
            self._finish_distraction_interval(now)
            self.completed_focus_rounds += 1
            self._persist_session_progress()
            if (
                self.completed_focus_rounds
                >= self.pomodoro_rounds_spin.value()
            ):
                self._notify(
                    "Pomodoro complete",
                    "Nice work—your focus cycle is complete.",
                    play_sound=self.sound_checkbox.isChecked(),
                )
                self.stop_session(completed=True)
                return
            self.current_phase = "break"
            self.phase_elapsed_seconds = 0
            self._apply_analysis_state()
            self.status_banner.setText(
                "Break time · distraction monitoring is paused"
            )
            self.tray.setToolTip("SoftCue · break")
            self.presence_signal.setText("Presence: break · analysis paused")
            self.phone_signal.setText("Phone: break · analysis paused")
            self.attention_signal.setText("Attention: break · analysis paused")
            self._notify(
                f"Round {self.completed_focus_rounds} complete",
                f"Take a {self.break_spin.value()}-minute break. "
                "Monitoring is paused.",
                play_sound=self.sound_checkbox.isChecked(),
            )
            if not self.auto_start_phases_checkbox.isChecked():
                self._set_paused(True, "break ready—resume when you are ready")
        else:
            self._persist_session_progress()
            self.current_phase = "focus"
            self.phase_elapsed_seconds = 0
            self._apply_analysis_state()
            self.status_banner.setText(
                "Monitoring · camera and local analysis are active"
            )
            self.tray.setToolTip("SoftCue · monitoring")
            self.presence_signal.setText("Presence: warming up…")
            self.phone_signal.setText("Phone: warming up…")
            self.attention_signal.setText("Attention: warming up…")
            next_round = self.completed_focus_rounds + 1
            self._notify(
                "Break complete",
                f"Ready for focus round {next_round}.",
                play_sound=self.sound_checkbox.isChecked(),
            )
            if not self.auto_start_phases_checkbox.isChecked():
                self._set_paused(
                    True, f"focus round {next_round} ready—resume when ready"
                )
        self._update_controls()
        self._update_timer_display()

    def _skip_break(self) -> None:
        if (
            self.session_active
            and self.current_phase == "break"
        ):
            self.session_paused = False
            self._advance_pomodoro_phase()

    def _handle_evidence(self, evidence: Evidence) -> None:
        if not self.session_active or not self.session_id:
            return
        trigger = self.state_machine.process(evidence)
        self._update_distraction_tracking(evidence.timestamp)
        self._update_camera_evidence_status(evidence)
        if trigger is None:
            return
        webcam = self.camera_worker.latest_jpeg if self.camera_worker else None
        screen = self.screen_worker.latest_jpeg if self.screen_worker else None
        self.store.add_event(self.session_id, trigger, webcam, screen)
        messages = {
            "phone": "A phone may be pulling your attention away.",
            "absence": "You have been away from the desk for a little while.",
            "away": "Gentle check-in: are you still with your study task?",
            "screen": "The active window may not match your study goal.",
        }
        if self.distraction_notifications_checkbox.isChecked():
            self._notify(
                "SoftCue check-in",
                messages.get(
                    trigger.category,
                    "Is this still part of your study session?",
                ),
                play_sound=self.sound_checkbox.isChecked(),
            )
        self.refresh_events()

    def _update_camera_evidence_status(self, evidence: Evidence) -> None:
        if evidence.source != "camera" or self.current_phase != "focus":
            return
        if evidence.label == "person_present":
            self.presence_signal.setText("✓ Presence: you are visible")
        elif evidence.label == "person_absent":
            elapsed, threshold = self.state_machine.candidate_progress(
                "absence", evidence.timestamp
            )
            remaining = max(0, math.ceil(threshold - elapsed))
            self.presence_signal.setText(
                f"⚠ Presence: nobody visible · alert in {remaining}s"
            )
        elif evidence.label == "phone_present":
            elapsed, threshold = self.state_machine.candidate_progress(
                "phone", evidence.timestamp
            )
            remaining = max(0, math.ceil(threshold - elapsed))
            self.phone_signal.setText(
                f"⚠ Phone: detected · alert in {remaining}s"
            )
        elif evidence.label == "no_phone":
            self.phone_signal.setText("✓ Phone: not detected")
        elif evidence.label == "study_pose":
            self.attention_signal.setText("✓ Attention: study position")
        elif evidence.label == "away":
            elapsed, threshold = self.state_machine.candidate_progress(
                "away", evidence.timestamp
            )
            remaining = max(0, math.ceil(threshold - elapsed))
            self.attention_signal.setText(
                f"⚠ Attention: looking away · alert in {remaining}s"
            )

    def _notify(self, title: str, message: str, play_sound: bool) -> None:
        self.status_banner.setText(f"⚠ {message}")
        QTimer.singleShot(8000, self._restore_status_banner)
        self.tray.showMessage(
            title,
            message,
            QSystemTrayIcon.MessageIcon.Information,
            6500,
        )
        if play_sound:
            try:
                import winsound

                winsound.MessageBeep(winsound.MB_OK)
            except Exception:
                pass

    def _restore_status_banner(self) -> None:
        if not self.session_active:
            self.status_banner.setText("Idle · camera and screen capture are off")
        elif self.session_paused:
            self.status_banner.setText(
                f"Paused · {self.current_phase} timer is stopped"
            )
        elif self.current_phase == "break":
            self.status_banner.setText(
                "Break time · distraction monitoring is paused"
            )
        else:
            self.status_banner.setText(
                "Monitoring · camera and local analysis are active"
            )

    def _show_camera_frame(self, frame: object) -> None:
        if (
            not self.isVisible()
            or self.tabs.currentWidget() is not self.camera_page
        ):
            return
        try:
            height, width, channels = frame.shape  # type: ignore[attr-defined]
            image = QImage(
                frame.data,  # type: ignore[attr-defined]
                width,
                height,
                channels * width,
                QImage.Format.Format_BGR888,
            ).copy()
            pixmap = QPixmap.fromImage(image).scaled(
                self.preview.size(),
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            self.preview.setPixmap(pixmap)
        except Exception:
            pass

    def _camera_status(self, message: str) -> None:
        self.camera_page_banner.setText(message)
        self.statusBar().showMessage(message, 6000)

    def _screen_status(self, message: str) -> None:
        self.statusBar().showMessage(message, 4000)

    def _camera_failed(self, message: str) -> None:
        self.camera_page_banner.setText("Camera unavailable · monitoring paused")
        self.presence_signal.setText("✕ Presence: camera unavailable")
        self.phone_signal.setText("✕ Phone: camera unavailable")
        self.attention_signal.setText("✕ Attention: camera unavailable")
        if self.session_active:
            self._set_paused(True, "camera unavailable")
        QMessageBox.warning(self, "Camera unavailable", message)

    def _screen_failed(self, message: str) -> None:
        self.statusBar().showMessage(message, 8000)

    def _camera_finished(self) -> None:
        if not self.session_active:
            self.preview.setText("Camera is off")
            self.camera_page_banner.setText(
                "The camera stays off until a focus session or calibration starts."
            )

    def _update_controls(self) -> None:
        self.start_button.setEnabled(not self.session_active)
        self.pause_button.setEnabled(self.session_active)
        self.stop_button.setEnabled(self.session_active)
        self.pause_button.setText("Resume" if self.session_paused else "Pause")
        self.tray_pause_action.setEnabled(self.session_active)
        self.tray_pause_action.setText(
            "Resume" if self.session_paused else "Pause"
        )
        self.goal_input.setEnabled(not self.session_active)
        self.duration_spin.setEnabled(not self.session_active)
        self.break_spin.setEnabled(not self.session_active)
        self.pomodoro_rounds_spin.setEnabled(not self.session_active)
        self.timer_preset_combo.setEnabled(not self.session_active)
        self.auto_start_phases_checkbox.setEnabled(not self.session_active)
        self.screen_checkbox.setEnabled(not self.session_active)
        self.calibrate_button.setEnabled(not self.session_active)
        self._update_monitoring_card()

    def _update_monitoring_card(self) -> None:
        if not self.session_active:
            self.monitoring_badge.setText("PREVIEW OPTIONAL")
            self.monitoring_state_label.setText(
                "Camera and screen analysis begin only when a focus session starts."
            )
            self.camera_page_banner.setText(
                "The camera stays off until a focus session or calibration starts."
            )
        elif self.session_paused:
            self.monitoring_badge.setText("MONITORING PAUSED")
            self.monitoring_state_label.setText(
                "The timer and all distraction analysis are currently paused."
            )
            self.camera_page_banner.setText(
                "Session paused · camera analysis is suspended"
            )
        elif self.current_phase == "break":
            self.monitoring_badge.setText("BREAK · ANALYSIS PAUSED")
            self.monitoring_state_label.setText(
                "Distraction analysis automatically pauses during Pomodoro breaks."
            )
            self.camera_page_banner.setText(
                "Break time · preview is available, analysis is paused"
            )
        else:
            sources = (
                "Camera and active-window analysis are running locally."
                if self.screen_checkbox.isChecked()
                else "Camera analysis is running locally; screen analysis is off."
            )
            self.monitoring_badge.setText("MONITORING ACTIVE")
            self.monitoring_state_label.setText(sources)
            self.camera_page_banner.setText(
                "Focus session active · local camera monitoring is running"
            )

    @staticmethod
    def _format_history_duration(seconds: float) -> str:
        total = max(0, round(seconds))
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours}h {minutes:02d}m"
        if minutes:
            return f"{minutes}m {secs:02d}s"
        return f"{secs}s"

    def _history_since(self) -> float | None:
        selected = str(self.history_range_combo.currentData())
        now = time.time()
        if selected == "today":
            return datetime.now().replace(
                hour=0, minute=0, second=0, microsecond=0
            ).timestamp()
        if selected == "week":
            return now - 7 * 86400
        if selected == "month":
            return now - 30 * 86400
        return None

    def refresh_history(self) -> None:
        if self.session_active:
            self._persist_session_progress()
        sessions = self.store.list_session_history(
            since=self._history_since()
        )
        tracked = [session for session in sessions if session.stats_available]
        studied = sum(session.study_seconds for session in tracked)
        distracted = sum(session.distracted_seconds for session in tracked)
        denominator = studied + distracted
        focus_rate = (studied / denominator * 100.0) if denominator else None

        self.history_study_value.setText(
            self._format_history_duration(studied)
        )
        self.history_distraction_value.setText(
            self._format_history_duration(distracted)
        )
        self.history_rate_value.setText(
            f"{focus_rate:.0f}%" if focus_rate is not None else "—"
        )
        self.history_sessions_value.setText(str(len(tracked)))

        self.history_table.setRowCount(len(sessions))
        status_names = {
            "active": "In progress",
            "completed": "Completed",
            "stopped": "Stopped",
            "interrupted": "Interrupted",
        }
        for row, session in enumerate(sessions):
            started = datetime.fromtimestamp(session.started_at).strftime(
                "%d %b %Y · %H:%M"
            )
            if session.stats_available:
                total_focus = session.study_seconds + session.distracted_seconds
                rate = (
                    f"{session.study_seconds / total_focus * 100:.0f}%"
                    if total_focus
                    else "—"
                )
                values = [
                    started,
                    session.goal,
                    self._format_history_duration(session.study_seconds),
                    self._format_history_duration(session.distracted_seconds),
                    self._format_history_duration(session.break_seconds),
                    rate,
                    str(session.completed_rounds),
                    status_names.get(session.status, session.status.title()),
                ]
            else:
                values = [
                    started,
                    session.goal,
                    "Not tracked",
                    "Not tracked",
                    "Not tracked",
                    "—",
                    "—",
                    status_names.get(session.status, session.status.title()),
                ]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column in (2, 3, 4, 5, 6):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.history_table.setItem(row, column, item)
        self.history_table.resizeColumnToContents(0)
        self.history_table.resizeColumnToContents(7)

    def refresh_events(self) -> None:
        events = self.store.list_events()
        self.events_table.setRowCount(len(events))
        for row, event in enumerate(events):
            when = datetime.fromtimestamp(event.triggered_at).strftime(
                "%d %b %Y, %H:%M"
            )
            values = [when, event.category.title(), event.reason, event.review_state]
            for column, value in enumerate(values):
                item = QTableWidgetItem(value)
                if column == 0:
                    item.setData(Qt.ItemDataRole.UserRole, event.id)
                self.events_table.setItem(row, column, item)
        self.events_table.resizeColumnsToContents()
        self.events_table.horizontalHeader().setSectionResizeMode(
            2, QHeaderView.ResizeMode.Stretch
        )

    def _event_selected(self) -> None:
        rows = self.events_table.selectionModel().selectedRows()
        if not rows:
            self._selected_event = None
            return
        event_id = self.events_table.item(rows[0].row(), 0).data(
            Qt.ItemDataRole.UserRole
        )
        self._selected_event = next(
            (event for event in self.store.list_events() if event.id == event_id),
            None,
        )
        if self._selected_event:
            self._load_event_image(
                self.event_webcam,
                self._selected_event.webcam_path,
                "No webcam evidence",
            )
            self._load_event_image(
                self.event_screen,
                self._selected_event.screen_path,
                "No screen evidence",
            )

    def _load_event_image(self, label: QLabel, path: str | None, empty: str) -> None:
        try:
            data = self.store.read_snapshot(path)
            if not data:
                label.setPixmap(QPixmap())
                label.setText(empty)
                return
            pixmap = QPixmap()
            pixmap.loadFromData(data)
            label.setText("")
            label.setPixmap(
                pixmap.scaled(
                    label.size(),
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
            )
        except Exception as exc:
            label.setPixmap(QPixmap())
            label.setText(f"Could not decrypt evidence\n{exc}")

    def _review_selected(self, state: str) -> None:
        if not self._selected_event:
            return
        self.store.set_review_state(self._selected_event.id, state)
        self.refresh_events()

    def _delete_selected(self) -> None:
        if not self._selected_event:
            return
        self.store.delete_event(self._selected_event.id)
        self._selected_event = None
        self.event_webcam.setPixmap(QPixmap())
        self.event_screen.setPixmap(QPixmap())
        self.event_webcam.setText("Webcam evidence")
        self.event_screen.setText("Screen evidence")
        self.refresh_events()

    def _clear_all(self) -> None:
        answer = QMessageBox.question(
            self,
            "Clear local history?",
            "This permanently deletes all SoftCue sessions and encrypted event "
            "evidence from this Windows account.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.Cancel,
            QMessageBox.StandardButton.Cancel,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.store.clear_all()
        self._selected_event = None
        self.refresh_events()
        self.event_webcam.setPixmap(QPixmap())
        self.event_screen.setPixmap(QPixmap())
        self.event_webcam.setText("Webcam evidence")
        self.event_screen.setText("Screen evidence")

    def _show_window(self) -> None:
        self.show()
        self.raise_()
        self.activateWindow()

    def _exit_app(self) -> None:
        self._exiting = True
        self.close()
        application = QApplication.instance()
        if application is not None:
            application.quit()

    def closeEvent(self, event: QCloseEvent) -> None:
        self._exiting = True
        self.shutdown()
        event.accept()
        application = QApplication.instance()
        if application is not None:
            application.quit()

    def shutdown(self) -> None:
        if self._shutdown_done:
            return
        self._shutdown_done = True
        self.preference_save_timer.stop()
        self._save_preferences(show_message=False)
        if self.session_active and self.session_id:
            now = time.time()
            self._update_distraction_tracking(now)
            self._finish_distraction_interval(now)
            self._persist_session_progress()
            self.store.end_session(self.session_id, status="interrupted")
        self.timer.stop()
        self._stop_screen_worker()
        self._stop_camera_worker()
        if self._wts_registered:
            try:
                ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(
                    int(self.winId())
                )
            except Exception:
                pass
        self.tray.hide()
        self.store.close()

    def showEvent(self, event: Any) -> None:
        super().showEvent(event)
        if not self._wts_registered:
            try:
                self._wts_registered = bool(
                    ctypes.windll.wtsapi32.WTSRegisterSessionNotification(
                        int(self.winId()), 0
                    )
                )
            except Exception:
                self._wts_registered = False

    def nativeEvent(self, event_type: Any, message: Any) -> tuple[bool, int]:
        try:
            from ctypes import wintypes

            msg = wintypes.MSG.from_address(int(message))
            if msg.message == 0x02B1 and int(msg.wParam) == 0x7:
                QTimer.singleShot(
                    0, lambda: self._set_paused(True, "Windows was locked")
                )
            elif msg.message == 0x0218 and int(msg.wParam) == 0x4:
                QTimer.singleShot(
                    0, lambda: self._set_paused(True, "the computer is sleeping")
                )
        except Exception:
            pass
        return super().nativeEvent(event_type, message)
