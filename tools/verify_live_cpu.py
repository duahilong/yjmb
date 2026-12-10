"""在真实管理员环境验证实时采样线程：能否读到 CPU 温度与风扇。"""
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

deadline = time.time() + 9
while time.time() < deadline:
    app.processEvents()
    time.sleep(0.05)

live_cpu.stop_live_cpu()

out = {
    "is_admin": bool(__import__("ctypes").windll.shell32.IsUserAnAdmin()),
    "sample_count": len(samples),
    "errors": errors,
    "with_temp": sum(1 for s in samples if s.get("temp") is not None),
    "with_fan": sum(1 for s in samples if s.get("fan") is not None),
    "first": samples[0] if samples else None,
    "last": samples[-1] if samples else None,
    "loads": [round(s["load"], 1) if s.get("load") is not None else None
              for s in samples[:8]],
}
path = os.path.join(os.environ["TEMP"], "verify_live_cpu.json")
with open(path, "w", encoding="utf-8") as handle:
    json.dump(out, handle, ensure_ascii=False, indent=2)
print("written", path)
