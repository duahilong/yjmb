import json
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, r"D:\Code-Project\jkmb")

from PySide6.QtWidgets import QApplication

from core.manager import CollectResult
from gui import live_cpu, theme
from gui.app import application_font, install_system_fonts
from gui.main_window import MainWindow
from tests.conftest import sample_cpu_data, sample_full_data, sample_storage_data

app = QApplication([])
install_system_fonts()
app.setFont(application_font())
app.setStyle("Fusion")
app.setStyleSheet(theme.build_qss())

window = MainWindow(auto_collect=False)
data = sample_full_data.__wrapped__(sample_cpu_data.__wrapped__(), sample_storage_data.__wrapped__())
result = CollectResult(data=data, errors=[], warnings=[], elapsed_seconds=1.0)
window._result = result
window.overview.set_result(result)
window.show()

rows = []
for width in (1150, 1200, 1440, 1900, 2400):
    window.resize(width, 900)
    app.processEvents()
    window.overview._on_live_cpu({"load": 25, "temp": 46, "fan": 1327, "power": 38})
    app.processEvents()
    card = window.overview._metric_cards["cpu"]
    label = card.subtitle_label
    widths = [window.overview._metric_cards[k].width()
              for k in ("cpu", "memory", "gpu", "storage")]
    rows.append({
        "window": width,
        "columns": window.overview._metrics_row.columns(),
        "card_widths": widths,
        "label_type": type(label).__name__,
        "label_text": getattr(label, "full_text", lambda: label.text())(),
        "label_hint_w": label.sizeHint().width(),
        "label_w": label.width(),
    })

live_cpu.stop_live_cpu()
window.close()

with open(os.path.join(os.environ["TEMP"], "probe_app_label.json"), "w",
          encoding="utf-8") as handle:
    json.dump(rows, handle, ensure_ascii=False, indent=2)
print("written")
