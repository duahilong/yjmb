"""
utils/lhm/storage_live.py - 从 LHM 快照提取每块物理盘的实时读数（0.9.4）

存储卡要的四样：

| 指标 | LHM 传感器 | 备注 |
|---|---|---|
| 空间占用率（大数字） | ``Load`` / ``Used Space`` | 这块盘已用百分比，与 CPU/GPU 的「占用%」同语义 |
| 读取速率 | ``Throughput`` / ``Read Rate`` | B/s |
| 写入速率 | ``Throughput`` / ``Write Rate`` | B/s |
| 温度 | ``Temperature`` / ``Composite Temperature`` | 缺失时退到第一个非阈值的 ``Temperature`` |

**温度必须过滤阈值**：NVMe 节点里还有 ``Warning Temperature``（81 °C）与
``Critical Temperature``（84 °C），它们是阈值不是读数——和当年内存 SPD 的
``Thermal Sensor High Limit`` 一样的坑，不过滤就会在卡片上冒出假温度。

这里只负责「把每块盘读出来」，**选哪块盘由界面决定**（默认 C: 所在物理盘），
所以返回的是列表而不是单个对象。
"""
from __future__ import annotations

import re

# 这些名字里带 Temperature 但不是读数
_THRESHOLD_WORDS = ("warning", "critical", "threshold", "limit")


def _number(value):
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _sensors_of(node) -> list[dict]:
    try:
        return list(node.get("sensors") or ())
    except Exception:  # pragma: no cover - 节点结构异常
        return []


def _find(sensors, sensor_type: str, name: str):
    for sensor in sensors:
        if sensor.get("type") != sensor_type:
            continue
        if (sensor.get("name") or "").strip() != name:
            continue
        value = _number(sensor.get("value"))
        if value is not None:
            return value
    return None


def _temperature(sensors):
    """主温度：``Composite Temperature``；没有就取第一个不是阈值的 Temperature。"""
    value = _find(sensors, "Temperature", "Composite Temperature")
    if value is not None:
        return value
    for sensor in sensors:
        if sensor.get("type") != "Temperature":
            continue
        name = (sensor.get("name") or "").strip()
        if any(word in name.lower() for word in _THRESHOLD_WORDS):
            continue
        value = _number(sensor.get("value"))
        if value is not None:
            return value
    return None


def extract_storage_live(snapshot) -> list[dict]:
    """返回每块盘的读数列表：``[{"name","activity","read","write","temp","life"}]``。

    读不到的字段是 ``None``（不是 0）。没有任何存储节点时返回空列表。
    """
    if snapshot is None or not getattr(snapshot, "available", False):
        return []
    try:
        nodes = list(snapshot.nodes("storage"))
    except Exception:  # pragma: no cover
        return []

    disks = []
    for node in nodes:
        sensors = _sensors_of(node)
        disks.append({
            "name": (node.get("name") or "").strip(),
            "identifier": (node.get("identifier") or "").strip(),
            "activity": _find(sensors, "Load", "Total Activity"),
            "read": _find(sensors, "Throughput", "Read Rate"),
            "write": _find(sensors, "Throughput", "Write Rate"),
            "temp": _temperature(sensors),
            "life": _find(sensors, "Level", "Life"),
            "used_space": _find(sensors, "Load", "Used Space"),
            # 总容量（GB 数值）：同型号多盘时用它做二次确认，避免选错盘
            "total_space": _find(sensors, "Data", "Total Space"),
        })
    return disks


def _norm_model(text: str | None) -> str:
    """归一化型号：去商标标记、统一小写、压缩空白。

    WMI 的型号和 LHM 的节点名常差 ``(R)`` / ``(TM)`` / 多余空格，
    不归一化会让「同一块盘」匹配不上。
    """
    if not text:
        return ""
    lowered = str(text).lower()
    for mark in ("(r)", "(tm)", "®", "™"):
        lowered = lowered.replace(mark, "")
    return re.sub(r"\s+", " ", lowered).strip()


def pick_disk(disks, model_hint: str = "", capacity_hint: float | None = None) -> dict | None:
    """按「C: 所在物理盘」挑一块，并在返回值里标注**匹配可信度**。

    返回的 dict 会多出两个键：
    - ``matched``：是否真的对上了 C: 所在物理盘（False = 退路，界面必须说明）；
    - ``ambiguous``：同型号多块盘、只能靠顺序挑了第一块。

    匹配顺序（**不再用双向子串一把梭**）：
    1. 归一化后完全相等；
    2. 互相包含（容忍容量后缀差异）；
    3. 多个候选时用总容量二次确认（差 5% 以内）；
    4. 还剩多个 → 取枚举顺序第一块并标 ``ambiguous``；
    5. 一个都对不上 → 退到第一块有读写速率的盘，``matched=False``。

    ``capacity_hint`` 是静态采集里 C: 所在物理盘的容量（GB）。
    """
    if not disks:
        return None
    hint = _norm_model(model_hint)
    candidates: list[dict] = []
    if hint:
        candidates = [d for d in disks if _norm_model(d.get("name")) == hint]
        if not candidates:
            candidates = [
                d for d in disks
                if _norm_model(d.get("name"))
                and (hint in _norm_model(d.get("name"))
                     or _norm_model(d.get("name")) in hint)
            ]

    matched = bool(candidates)
    ambiguous = False
    if len(candidates) > 1 and capacity_hint:
        def _close(disk: dict) -> bool:
            total = disk.get("total_space")
            if total in (None, 0):
                return False
            try:
                return abs(float(total) - float(capacity_hint)) <= float(capacity_hint) * 0.05
            except (TypeError, ValueError):
                return False

        narrowed = [d for d in candidates if _close(d)]
        if narrowed:
            candidates = narrowed
    if len(candidates) > 1:
        ambiguous = True
        candidates = candidates[:1]

    if not candidates:
        # 退路：第一块真的能读到速率的盘（USB 桥接盘通常连节点都没有）
        for disk in disks:
            if disk.get("read") is not None or disk.get("write") is not None:
                candidates = [disk]
                break
        if not candidates:
            candidates = disks[:1]

    chosen = dict(candidates[0])
    chosen["matched"] = matched
    chosen["ambiguous"] = ambiguous
    return chosen


def format_rate(value) -> str:
    """B/s → 自适应单位（``0 B/s`` / ``12.3 KB/s`` / ``4.5 MB/s``）。"""
    if value is None:
        return ""
    value = float(value)
    if value <= 0:
        return "0 B/s"
    for unit, scale in (("GB/s", 1024 ** 3), ("MB/s", 1024 ** 2), ("KB/s", 1024)):
        if value >= scale:
            return f"{value / scale:.1f} {unit}"
    return f"{value:.0f} B/s"
