from __future__ import annotations

import ctypes
import os
import signal
import sys
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QColor, QIcon, QPalette
from PySide6.QtWidgets import QApplication

from .ui import MainWindow


os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")
os.environ.setdefault("ABSL_MIN_LOG_LEVEL", "2")

STYLESHEET = """
QWidget {
    font-family: "Segoe UI";
    font-size: 10pt;
    color: #e7edf9;
}
QMainWindow, QDialog, QMessageBox {
    background-color: #090f1f;
}
QScrollArea {
    background-color: transparent;
    border: 0;
}
QTabWidget::pane {
    background-color: #090f1f;
    border: 0;
    top: -1px;
}
QTabBar {
    background-color: #090f1f;
}
QTabBar::tab {
    min-width: 116px;
    color: #aeb9d0;
    background-color: #121b32;
    border: 1px solid #25324f;
    border-bottom: 0;
    padding: 10px 16px;
}
QTabBar::tab:first {
    border-top-left-radius: 6px;
}
QTabBar::tab:last {
    border-top-right-radius: 6px;
}
QTabBar::tab:selected {
    color: #12182b;
    background-color: #f5a65b;
    border-color: #ffd29d;
    font-weight: 700;
}
QTabBar::tab:hover:!selected {
    color: #f2f5fb;
    background-color: #202d4c;
}
QLabel, QCheckBox, QRadioButton {
    color: #e7edf9;
    background-color: transparent;
}
QGroupBox {
    color: #dfe7f7;
    background-color: #111a31;
    border: 1px solid #2e3d60;
    border-radius: 11px;
    margin-top: 12px;
    padding: 14px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 5px;
}
QLineEdit, QSpinBox, QComboBox, QPlainTextEdit {
    color: #f3f6fc;
    background-color: #17213a;
    border: 1px solid #435276;
    border-radius: 7px;
    padding: 8px;
    selection-color: #12182b;
    selection-background-color: #f5a65b;
}
QLineEdit:focus, QSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus {
    border: 2px solid #7ad8b6;
}
QComboBox QAbstractItemView {
    color: #f3f6fc;
    background-color: #17213a;
    border: 1px solid #435276;
    selection-color: #12182b;
    selection-background-color: #f5a65b;
}
QCheckBox {
    spacing: 8px;
}
QPushButton {
    color: #edf1fb;
    background-color: #283453;
    border: 1px solid #465679;
    border-radius: 8px;
    padding: 9px 15px;
    font-weight: 600;
}
QPushButton:hover {
    color: #ffffff;
    background-color: #38466c;
}
QPushButton:disabled {
    color: #77839b;
    background-color: #1c253b;
    border-color: #35415c;
}
#primaryButton {
    color: #12182b;
    background-color: #f5a65b;
    border-color: #ffd29d;
    font-weight: 700;
}
#primaryButton:hover {
    color: #12182b;
    background-color: #ffbd7a;
}
#dangerButton {
    color: #ffd9df;
    background-color: #502535;
    border-color: #814054;
}
#dangerButton:hover {
    background-color: #683044;
}
#heroCard {
    background-color: #0a1021;
    border: 1px solid #2a385a;
    border-radius: 12px;
}
#headerTitle {
    color: #ffffff;
    font-size: 18pt;
    font-weight: 700;
}
#headerSubtitle {
    color: #b9c4dc;
}
#privacyPill {
    color: #c7f9e8;
    background-color: #163c3c;
    border: 1px solid #28615c;
    border-radius: 10px;
    padding: 7px 11px;
    font-size: 9pt;
    font-weight: 700;
}
#statusBanner {
    color: #dce5f7;
    background-color: #11192f;
    border: 1px solid #2e3d60;
    border-radius: 9px;
    padding: 9px;
    font-weight: 600;
}
#preview {
    color: #d6dbea;
    background-color: #171c29;
    border: 1px solid #0d111b;
    border-radius: 10px;
}
#timer {
    color: #ffffff;
    font-size: 38pt;
    font-weight: 700;
}
#timerCard {
    background-color: #0c1428;
    border: 1px solid #2d3b5c;
}
#phaseBadge {
    color: #d7d3ff;
    background-color: #302b69;
    border: 1px solid #5e57a8;
    border-radius: 10px;
    padding: 5px 13px;
    font-size: 9pt;
    font-weight: 800;
}
#phaseBadge[phase="focus"] {
    color: #baf4dc;
    background-color: #1d4b3d;
    border-color: #367c64;
}
#phaseBadge[phase="break"] {
    color: #ffe7a6;
    background-color: #584019;
    border-color: #8a6827;
}
#roundLabel {
    color: #bdc8de;
    font-weight: 600;
}
#historyTitle {
    color: #ffffff;
    font-size: 20pt;
    font-weight: 750;
}
#headerSubtitleLight {
    color: #b9c4dc;
}
#historyMetricCard {
    background-color: #111a31;
    border: 1px solid #2e3d60;
    border-radius: 11px;
}
#historyMetricValue {
    color: #ffffff;
    font-size: 20pt;
    font-weight: 750;
}
#historyMetricLabel {
    color: #9eabc4;
    font-size: 8pt;
    font-weight: 750;
}
#historyNote {
    color: #b5c0d6;
    background-color: #11192f;
    border: 1px solid #2e3d60;
    border-radius: 8px;
    padding: 9px 12px;
}
QProgressBar {
    min-height: 9px;
    max-height: 9px;
    background-color: #303b57;
    border: 0;
    border-radius: 4px;
}
QProgressBar::chunk {
    background-color: #7ad8b6;
    border-radius: 4px;
}
#dialogTitle {
    font-size: 14pt;
    font-weight: 700;
}
#muted {
    color: #a9b5cc;
}
#presenceSignal, #phoneSignal, #attentionSignal {
    color: #dce5f5;
    background-color: #19243e;
    border: 1px solid #334363;
    border-radius: 7px;
    padding: 7px 10px;
}
QTableWidget {
    color: #e7edf9;
    background-color: #10192e;
    alternate-background-color: #151f38;
    border: 1px solid #334363;
    border-radius: 6px;
    gridline-color: #283654;
    selection-color: white;
    selection-background-color: #4e49a8;
}
QHeaderView::section {
    color: #dce5f7;
    background-color: #202b47;
    border: 0;
    border-right: 1px solid #354563;
    border-bottom: 1px solid #354563;
    padding: 8px;
    font-weight: 600;
}
QTableCornerButton::section {
    background-color: #202b47;
    border: 0;
    border-right: 1px solid #354563;
    border-bottom: 1px solid #354563;
}
QStatusBar {
    color: #aeb9d0;
    background-color: #0e1629;
}
QMenu {
    color: #e7edf9;
    background-color: #151f36;
    border: 1px solid #3b4a69;
}
QMenu::item:selected {
    color: #12182b;
    background-color: #f5a65b;
}
QToolTip {
    color: #f3f6fc;
    background-color: #17213a;
    border: 1px solid #536281;
    padding: 5px;
}
QScrollBar:vertical {
    background-color: #0d1528;
    width: 12px;
    margin: 0;
}
QScrollBar::handle:vertical {
    background-color: #435276;
    border-radius: 5px;
    min-height: 28px;
}
QScrollBar::handle:vertical:hover {
    background-color: #59698f;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical,
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
    background: none;
    height: 0;
}
QScrollBar:horizontal {
    background-color: #0d1528;
    height: 12px;
    margin: 0;
}
QScrollBar::handle:horizontal {
    background-color: #435276;
    border-radius: 5px;
    min-width: 28px;
}
QScrollBar::handle:horizontal:hover {
    background-color: #59698f;
}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal,
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {
    background: none;
    width: 0;
}
"""


def apply_theme(app: QApplication) -> None:
    """Apply SoftCue's deterministic warm dusk palette."""
    app.setStyle("Fusion")
    palette = QPalette()
    palette.setColor(QPalette.ColorRole.Window, QColor("#0d1222"))
    palette.setColor(QPalette.ColorRole.WindowText, QColor("#e7edf9"))
    palette.setColor(QPalette.ColorRole.Base, QColor("#12182b"))
    palette.setColor(QPalette.ColorRole.AlternateBase, QColor("#18213a"))
    palette.setColor(QPalette.ColorRole.ToolTipBase, QColor("#17213a"))
    palette.setColor(QPalette.ColorRole.ToolTipText, QColor("#f3f6fc"))
    palette.setColor(QPalette.ColorRole.Text, QColor("#e8eef9"))
    palette.setColor(QPalette.ColorRole.Button, QColor("#243252"))
    palette.setColor(QPalette.ColorRole.ButtonText, QColor("#e8eef9"))
    palette.setColor(QPalette.ColorRole.BrightText, QColor("#ffffff"))
    palette.setColor(QPalette.ColorRole.Link, QColor("#7ad8b6"))
    palette.setColor(QPalette.ColorRole.Highlight, QColor("#f5a65b"))
    palette.setColor(QPalette.ColorRole.HighlightedText, QColor("#12182b"))
    palette.setColor(QPalette.ColorRole.PlaceholderText, QColor("#8490aa"))
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.Text,
        QColor("#76829b"),
    )
    palette.setColor(
        QPalette.ColorGroup.Disabled,
        QPalette.ColorRole.ButtonText,
        QColor("#76829b"),
    )
    app.setPalette(palette)
    app.setStyleSheet(STYLESHEET)


def main() -> int:
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
                "SoftCue.Local"
            )
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("SoftCue")
    app.setOrganizationName("SoftCue")
    app.setQuitOnLastWindowClosed(False)
    icon_path = Path(__file__).resolve().parent / "assets" / "softcue_icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    apply_theme(app)
    window = MainWindow()
    app.aboutToQuit.connect(window.shutdown)

    def request_exit(*_args: object) -> None:
        QTimer.singleShot(0, window._exit_app)

    signal.signal(signal.SIGINT, request_exit)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, request_exit)
    signal_heartbeat = QTimer(app)
    signal_heartbeat.setInterval(200)
    signal_heartbeat.timeout.connect(lambda: None)
    signal_heartbeat.start()

    window.show()
    return app.exec()
