"""在提权环境下测量 LHM 各硬件组 + 传感器的真实开销。

用法（需管理员）：python tools/bench_admin_lhm.py <输出json>
"""
import json
import os
import sys
import time

sys.path.insert(0, r"D:\Code-Project\jkmb")

import ctypes


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def bench(groups, sensors):
    from utils.lhm import provider

    provider.reset()
    t0 = time.perf_counter()
    with provider.open_batch(groups, enable_sensors=sensors):
        open_ms = (time.perf_counter() - t0) * 1000
        t1 = time.perf_counter()
        snap = provider.snapshot()
        refresh_ms = (time.perf_counter() - t1) * 1000
        result = {
            "open_ms": round(open_ms, 1),
            "refresh_ms": round(refresh_ms, 1),
            "nodes": len(snap.nodes()) if snap else 0,
            "sensors": snap.sensor_count() if snap else 0,
            "valued": snap.valued_count() if snap else 0,
            "storage_nodes": len(snap.nodes("storage")) if snap else 0,
            "cpu_temps": sum(
                1 for s in (snap.sensors("cpu", "Temperature") if snap else [])
                if s["value"] is not None
            ),
            "mb_temps": sum(
                1 for s in (snap.sensors("motherboard", "Temperature") if snap else [])
                if s["value"] is not None
            ),
            "fans": sum(
                1 for s in (snap.sensors("motherboard", "Fan") if snap else [])
                if s["value"] is not None
            ),
        }
    provider.reset()
    return result


def main():
    out = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bench_admin_lhm.json")
    payload = {"is_admin": is_admin(), "cases": {}}
    if not payload["is_admin"]:
        payload["error"] = "未提权，测量无意义"
    else:
        payload["cases"]["smbios_only"] = bench(
            ("cpu", "motherboard", "memory", "gpu", "storage"), False)
        # 逐组定位：每组单独开启，找出真正的耗时来源
        for group in ("cpu", "motherboard", "memory", "gpu", "storage"):
            payload["cases"][f"group_{group}"] = bench((group,), True)
        payload["cases"]["sensors_gpu_only"] = bench(("gpu",), True)
        payload["cases"]["sensors_cpu_gpu"] = bench(("cpu", "gpu"), True)
        payload["cases"]["sensors_no_storage"] = bench(
            ("cpu", "motherboard", "memory", "gpu"), True)
        payload["cases"]["sensors_storage_only"] = bench(("storage",), True)
        payload["cases"]["sensors_all"] = bench(
            ("cpu", "motherboard", "memory", "gpu", "storage"), True)
    with open(out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
