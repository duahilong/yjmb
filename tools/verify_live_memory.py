"""在管理员环境验证：内存占用 + DIMM 温度能否通过实时采样拿到。"""
import json
import os
import sys
import time

sys.path.insert(0, r"D:\Code-Project\jkmb")
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication

from gui import live_cpu

app = QApplication([])
samples = []
errors = []

worker = live_cpu.worker()
worker.sample.connect(lambda p: samples.append(p))
worker.sensor_error.connect(lambda m: errors.append(m))
live_cpu.start_live_cpu()

deadline = time.time() + 12
while time.time() < deadline:
    app.processEvents()
    time.sleep(0.05)

live_cpu.stop_live_cpu()

with_temps = [s for s in samples if s.get("memory_temps")]
out = {
    "is_admin": bool(__import__("ctypes").windll.shell32.IsUserAnAdmin()),
    "sample_count": len(samples),
    "errors": errors,
    "with_memory_load": sum(1 for s in samples if s.get("memory_load") is not None),
    "with_memory_temps": len(with_temps),
    "first": samples[0] if samples else None,
    "temps_last": with_temps[-1]["memory_temps"] if with_temps else None,
    "loads": [round(s["memory_load"], 1) for s in samples
              if s.get("memory_load") is not None][:8],
}
path = os.path.join(os.environ["TEMP"], "verify_live_memory.json")
with open(path, "w", encoding="utf-8") as handle:
    json.dump(out, handle, ensure_ascii=False, indent=2)
print("written", path)
