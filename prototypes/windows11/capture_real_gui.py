"""Capture the real PySide6 GUI with demo data for visual regression."""
from __future__ import annotations

import os
import sys
import time
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.manager import CollectResult
from gui import theme
from gui.app import application_font, install_system_fonts
from gui.main_window import MainWindow
from tests.conftest import sample_cpu_data, sample_full_data, sample_storage_data

OUT = ROOT / "prototypes" / "windows11" / "out"
OUT.mkdir(parents=True, exist_ok=True)


def demo_result() -> CollectResult:
    cpu = sample_cpu_data.__wrapped__()
    storage = sample_storage_data.__wrapped__()
    data = sample_full_data.__wrapped__(cpu, storage)
    return CollectResult(data=data, errors=[], warnings=[], elapsed_seconds=1.73)


def main():
    app = QApplication([])
    install_system_fonts()
    app.setFont(application_font())
    app.setStyle("Fusion")
    app.setStyleSheet(theme.build_qss())
    window = MainWindow(auto_collect=False)
    result = demo_result()
    window._result = result
    window.overview.set_result(result)
    window.detail.set_result(result)
    window.resize(1440, 900)
    window.show()
    app.processEvents()
    time.sleep(0.15)
    app.processEvents()
    window.grab().save(str(OUT / "10-real-gui-overview.png"))

    window.navigate("cpu")
    app.processEvents()
    time.sleep(0.10)
    app.processEvents()
    window.grab().save(str(OUT / "11-real-gui-cpu-detail.png"))

    window.navigate("motherboard")
    app.processEvents()
    time.sleep(0.10)
    app.processEvents()
    window.grab().save(str(OUT / "14-real-gui-motherboard-detail.png"))

    window.navigate("settings")
    app.processEvents()
    time.sleep(0.10)
    app.processEvents()
    window.grab().save(str(OUT / "12-real-gui-settings.png"))

    from gui import prefs
    prefs.gui_prefs = lambda: {
        "theme": "dark", "density": "standard", "on_top": False,
        "zoom": 1.0, "show_labels": True, "show_empty": False,
    }
    window.apply_appearance(rebuild=True)
    window.navigate("overview")
    app.processEvents()
    time.sleep(0.15)
    app.processEvents()
    window.grab().save(str(OUT / "13-real-gui-overview-dark.png"))
    window.close()
    print("Captured real GUI screenshots")


if __name__ == "__main__":
    main()
