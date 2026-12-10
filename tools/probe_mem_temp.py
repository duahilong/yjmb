"""探测 LHM memory 组的温度传感器（需管理员，SPD 走 SMBus）。"""
import json
import os
import sys
import time

sys.path.insert(0, r"D:\Code-Project\jkmb")

import ctypes


def main():
    from utils.lhm import provider

    out = os.path.join(os.environ.get("TEMP", "."), "probe_mem_temp.json")
    payload = {"is_admin": bool(ctypes.windll.shell32.IsUserAnAdmin())}

    provider.reset()
    started = time.perf_counter()
    with provider.open_batch(
        ("cpu", "motherboard", "memory", "gpu"),
        enable_sensors=True,
        sensor_groups=("cpu", "motherboard", "memory"),
    ):
        payload["open_ms"] = round((time.perf_counter() - started) * 1000, 1)
        t1 = time.perf_counter()
        snap = provider.snapshot()
        payload["refresh_ms"] = round((time.perf_counter() - t1) * 1000, 1)

        nodes = []
        for node in snap.nodes("memory"):
            sensors = [{
                "type": s["type"],
                "name": s["name"],
                "value": s["value"],
                "unit": s["unit"],
            } for s in node["sensors"]]
            nodes.append({
                "name": node["name"],
                "identifier": node["identifier"],
                "sensor_count": len(sensors),
                "sensors": sensors,
            })
        payload["memory_nodes"] = nodes

        # 单独列出所有温度类传感器
        temps = [
            {"node": node["name"], "name": s["name"], "value": s["value"]}
            for node in snap.nodes("memory")
            for s in node["sensors"]
            if s["type"] == "Temperature"
        ]
        payload["memory_temps"] = temps

        # 第二次刷新看是否稳定（轮询可行性）
        t2 = time.perf_counter()
        snap2 = provider.snapshot(refresh=True)
        payload["refresh2_ms"] = round((time.perf_counter() - t2) * 1000, 1)
        payload["temps_after_second_refresh"] = [
            {"node": node["name"], "name": s["name"], "value": s["value"]}
            for node in snap2.nodes("memory")
            for s in node["sensors"]
            if s["type"] == "Temperature"
        ]
    provider.reset()

    with open(out, "w", encoding="utf-8") as handle:
        json.dump(payload, handle, ensure_ascii=False, indent=2)
    print("written", out)


if __name__ == "__main__":
    main()
