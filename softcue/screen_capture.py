from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Any


@dataclass(slots=True)
class ForegroundCapture:
    process_name: str
    window_title: str
    image: Any
    jpeg: bytes


def capture_foreground_window() -> ForegroundCapture | None:
    """Capture only the current foreground-window rectangle."""
    try:
        import mss
        import psutil
        import win32gui
        import win32process
        from PIL import Image

        hwnd = win32gui.GetForegroundWindow()
        if not hwnd or not win32gui.IsWindowVisible(hwnd):
            return None
        title = win32gui.GetWindowText(hwnd).strip() or "Untitled window"
        _, pid = win32process.GetWindowThreadProcessId(hwnd)
        try:
            process_name = psutil.Process(pid).name()
        except (psutil.Error, OSError):
            process_name = "unknown"

        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        width = right - left
        height = bottom - top
        if width < 20 or height < 20:
            return None

        with mss.mss() as grabber:
            monitor = {"left": left, "top": top, "width": width, "height": height}
            shot = grabber.grab(monitor)
            image = Image.frombytes("RGB", shot.size, shot.rgb)
        image.thumbnail((960, 720))
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=82, optimize=True)
        return ForegroundCapture(process_name, title, image, output.getvalue())
    except Exception:
        return None
