"""Diagnostic: enumerate visible top-level windows for the HWInfo process."""
from __future__ import annotations

import ctypes
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.constants import ALL_CATEGORIES
from core.manager import CollectResult
from gui import theme
from gui.app import application_font, install_system_fonts
from gui.main_window import MainWindow
from tests.conftest import sample_cpu_data, sample_full_data, sample_storage_data

user32 = ctypes.windll.user32
WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)


def visible_windows(pid: int) -> list[tuple[str, str]]:
    result: list[tuple[str, str]] = []

    def callback(hwnd, _param):
        if not user32.IsWindowVisible(hwnd):
            return True
        window_pid = ctypes.c_ulong()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(window_pid))
        if window_pid.value != pid:
            return True
        title = ctypes.create_unicode_buffer(512)
        class_name = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, title, 512)
        user32.GetClassNameW(hwnd, class_name, 256)
        result.append((class_name.value, title.value))
        return True

    user32.EnumWindows(WNDENUMPROC(callback), 0)
    return result


def main():
    app = QApplication([])
    install_system_fonts()
    app.setFont(application_font())
    app.setStyleSheet(theme.build_qss())
    window = MainWindow(auto_collect=False)
    data = sample_full_data.__wrapped__(sample_cpu_data.__wrapped__(), sample_storage_data.__wrapped__())
    result = CollectResult(data=data, errors=[], warnings=[], elapsed_seconds=1.73)
    window._result = result
    window.overview.set_result(result)
    window.detail.set_result(result)
    window.show()
    app.processEvents()
    time.sleep(0.3)
    pid = os.getpid()
    print("BASE", visible_windows(pid))
    for category in ALL_CATEGORIES:
        window.navigate(category)
        app.processEvents()
        time.sleep(0.25)
        print("NAV", category, visible_windows(pid))
    window.navigate("overview")
    window.start_collect()
    for _ in range(20):
        app.processEvents()
        time.sleep(0.2)
        print("REFRESH", visible_windows(pid))
    window.close()


if __name__ == "__main__":
    main()
