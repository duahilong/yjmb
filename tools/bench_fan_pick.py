"""tools/bench_fan_pick.py - 验证 CPU 风扇判定不增加开销

用户要求：新增功能不能影响启动速度与性能。这里把三类成本量出来：

1. **纯计算成本**：``FanPicker.observe() + decide()``（基于已有快照字典）
2. **帧成本增量**：一次 LHM 刷新（原来就有） vs 刷新 + 判定
3. **启动成本**：新建判定器（只读配置，不碰 LHM）

用法（管理员，风扇读数为空时判定无意义）：

    python tools/bench_fan_pick.py [输出json]
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _fake_snapshot(fans):
    """构造最小快照字典：与 LhmSnapshot 的 nodes()/sensors() 接口一致。"""
    sensors = []
    for name, rpm in fans.items():
        sensors.append({"type": "Fan", "name": name, "value": rpm, "unit": "RPM"})
        sensors.append({"type": "Control", "name": name, "value": 50.0, "unit": "%"})
    node = {"name": "ITE IT8613E", "type": "SuperIO", "category": "motherboard",
            "sensors": sensors, "sub_hardware": []}

    class Snap:
        available = True
        hardware = [node]

        def nodes(self, category=None):
            return [node]

        def sensors(self, category, sensor_type=None):
            return [s for s in sensors if sensor_type is None or s["type"] == sensor_type]

    return Snap()


def bench_pure(rounds: int = 2000) -> dict:
    """纯计算成本：窗口满载时的 observe + decide。"""
    from utils.lhm.fan_pick import FanPicker

    picker = FanPicker()
    snap = _fake_snapshot({"Fan #1": 0.0, "Fan #2": 1267.0, "Fan #3": 1180.0,
                           "Fan #4": 0.0, "Fan #5": 0.0})
    for i in range(40):  # 先把 30 点窗口填满，测最坏情况
        snap.hardware[0]["sensors"][1]["value"] = 1245.0 + (i % 7) * 8.0
        picker.observe(snap)

    samples = []
    for i in range(rounds):
        snap.hardware[0]["sensors"][1]["value"] = 1245.0 + (i % 11) * 7.0
        started = time.perf_counter()
        picker.observe(snap)
        picker.decide()
        samples.append((time.perf_counter() - started) * 1_000_000)  # µs

    return {
        "rounds": rounds,
        "median_us": round(statistics.median(samples), 2),
        "max_us": round(max(samples), 2),
        "p95_us": round(sorted(samples)[int(len(samples) * 0.95)], 2),
    }


def bench_ctor(rounds: int = 200) -> dict:
    """判定器构造成本（配置读取在采样线程里，不在启动关键路径）。"""
    from utils.lhm.fan_pick import FanPicker

    samples = []
    for _ in range(rounds):
        started = time.perf_counter()
        FanPicker(mapping={"board": "H510M LIGHTXY", "cpu": "Fan #2"})
        samples.append((time.perf_counter() - started) * 1_000_000)
    return {"median_us": round(statistics.median(samples), 2), "max_us": round(max(samples), 2)}


def bench_frame(rounds: int = 6) -> dict:
    """真实 LHM：一次刷新 vs 刷新 + 判定（需要管理员）。"""
    try:
        from utils.lhm.session import LhmSession
        from utils.lhm.fan_pick import FanPicker
    except Exception as exc:
        return {"error": repr(exc)}

    session = LhmSession(enable_sensors=True,
                         sensor_groups=("cpu", "motherboard"))
    if not session.available:
        session.close()
        return {"error": session.error or "LHM 不可用"}
    picker = FanPicker()
    plain, with_pick = [], []
    for _ in range(rounds):
        started = time.perf_counter()
        session.refresh()
        plain.append((time.perf_counter() - started) * 1000)
        time.sleep(0.4)

        started = time.perf_counter()
        snap = session.refresh()
        picker.observe(snap)
        picker.decide()
        with_pick.append((time.perf_counter() - started) * 1000)
        time.sleep(0.4)
    session.close()
    return {
        "refresh_only_ms": round(statistics.median(plain), 1),
        "refresh_plus_pick_ms": round(statistics.median(with_pick), 1),
        "delta_ms": round(statistics.median(with_pick) - statistics.median(plain), 3),
        "admin": bool(getattr(session, "is_admin", False)),
    }


def main() -> int:
    result = {
        "pure_calc": bench_pure(),
        "picker_ctor": bench_ctor(),
        "lhm_frame": bench_frame(),
    }
    payload = json.dumps(result, ensure_ascii=False, indent=2)
    print(payload)
    if len(sys.argv) > 1:
        with open(sys.argv[1], "w", encoding="utf-8") as f:
            f.write(payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
