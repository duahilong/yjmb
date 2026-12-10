"""测量 LHM 持续刷新的开销（管理员），判断能否支撑 1Hz 实时曲线。

用法：python tools/bench_live_refresh.py <输出json>
"""
import json
import os
import statistics
import sys
import time

sys.path.insert(0, r"D:\Code-Project\jkmb")


def bench(groups, rounds=12):
    from utils.lhm import provider

    provider.reset()
    out = {"groups": list(groups), "open_ms": None, "refreshes": [], "samples": {}}
    t0 = time.perf_counter()
    with provider.open_batch(groups, enable_sensors=True,
                             sensor_groups=groups):
        out["open_ms"] = round((time.perf_counter() - t0) * 1000, 1)
        for _ in range(rounds):
            t1 = time.perf_counter()
            snap = provider.snapshot(refresh=True)
            out["refreshes"].append(round((time.perf_counter() - t1) * 1000, 1))
        # 取样最后一次的读数
        out["samples"] = {
            "cpu_total_load": snap.first_value("cpu", "Load", "CPU Total"),
            "cpu_package_temp": snap.first_value("cpu", "Temperature", "CPU Package"),
            "cpu_fan_rpm": snap.first_value("motherboard", "Fan", "CPU Fan"),
            "pump_fan_rpm": snap.first_value("motherboard", "Fan", "Pump Fan"),
            "mb_cpu_temp": snap.first_value("motherboard", "Temperature", "CPU"),
            "cpu_power": snap.first_value("cpu", "Power", "CPU Package"),
        }
    provider.reset()
    vals = [r for r in out["refreshes"][2:]]  # 丢掉前两次（含一次性初始化）
    if vals:
        out["steady_avg_ms"] = round(statistics.mean(vals), 1)
        out["steady_max_ms"] = max(vals)
    return out


def main():
    out_path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(
        os.environ.get("TEMP", "."), "bench_live.json")
    import ctypes
    payload = {"is_admin": bool(ctypes.windll.shell32.IsUserAnAdmin())}
    payload["cpu_mb"] = bench(("cpu", "motherboard"))
    payload["cpu_only"] = bench(("cpu",))
    with open(out_path, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()
