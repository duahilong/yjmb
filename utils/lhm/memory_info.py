"""
utils/lhm/memory_info.py - 从 LHM 快照提取内存占用与 DIMM 温度

LHM 的 ``memory`` 组里有两类节点：

- ``Total Memory`` / ``Virtual Memory`` —— 实时占用（``Load/Memory`` 百分比）
- ``Golden Empire - ... (#0)`` 这类 —— 每根内存条，挂 SPD 信息与温度

温度传感器里只有名字形如 ``DIMM #0`` / ``DIMM #2`` 的是真实温度读数，其余
``Thermal Sensor High Limit``、``Temperature Sensor Resolution`` 之类是阈值和
分辨率，**必须过滤掉**，否则卡片上会出现 55 °C / 85 °C / 0.25 °C 这种假温度。
"""
from __future__ import annotations

import re

_DIMM_RE = re.compile(r"^DIMM\s*#?\s*(\d+)$", re.IGNORECASE)

# 这些名字里带 Temperature 但不是读数
_NOT_A_READING = ("limit", "resolution", "threshold")


def is_dimm_temperature(name: str) -> bool:
    """传感器名是否是真实的 DIMM 温度读数。"""
    text = (name or "").strip()
    lowered = text.lower()
    if any(word in lowered for word in _NOT_A_READING):
        return False
    return bool(_DIMM_RE.match(text))


def extract_dimm_temps(snapshot) -> list[dict]:
    """按内存条顺序返回 ``[{"name": "DIMM #0", "value": 30.5}]``。

    读不到温度的内存条不会出现在结果里；一根都没有就返回空列表。
    """
    if snapshot is None or not getattr(snapshot, "available", False):
        return []

    found = []
    for node in snapshot.nodes("memory"):
        temps = []
        for sensor in node.get("sensors") or ():
            if sensor.get("type") != "Temperature":
                continue
            if not is_dimm_temperature(sensor.get("name") or ""):
                continue
            value = sensor.get("value")
            if value is None:
                continue
            temps.append({"name": (sensor.get("name") or "").strip(), "value": float(value)})
        if temps:
            # 同一条内存条一般只有一个读数；万一多个，按名字排序取全部
            temps.sort(key=lambda item: item["name"])
            found.extend(temps)

    # 按 DIMM 编号排序，保证卡片上顺序稳定（DIMM #0 在左，#2 在后）
    def _index(item):
        match = _DIMM_RE.match(item["name"])
        return int(match.group(1)) if match else 999

    found.sort(key=_index)
    return found


def extract_memory_load(snapshot) -> float | None:
    """物理内存占用百分比（``Total Memory`` 节点上的 ``Load/Memory``）。"""
    if snapshot is None or not getattr(snapshot, "available", False):
        return None
    for node in snapshot.nodes("memory"):
        if "total memory" not in (node.get("name") or "").lower():
            continue
        for sensor in node.get("sensors") or ():
            if sensor.get("type") == "Load" and sensor.get("name") == "Memory":
                value = sensor.get("value")
                if value is not None:
                    return round(float(value), 1)
    return None
