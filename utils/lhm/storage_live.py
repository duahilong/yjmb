"""
utils/lhm/storage_live.py - 从 LHM 快照提取每块物理盘的实时读数（0.9.4）

存储卡要的四样：

| 指标 | LHM 传感器 | 备注 |
|---|---|---|
| 活动率（大数字） | ``Load`` / ``Total Activity`` | 磁盘忙碌百分比，与 CPU/GPU 的「占用%」同语义 |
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
        })
    return disks


def pick_disk(disks, model_hint: str = "") -> dict | None:
    """按「C: 所在物理盘」挑一块；挑不到就退到第一块有读写速率的盘。

    ``model_hint`` 是静态采集里 C: 所在物理盘的型号（如 ``Samsung SSD 980 PRO 1TB``）。
    匹配规则：型号互相包含（大小写不敏感），因为 LHM 的节点名和 WMI 的型号
    可能差几个字符（空格/容量后缀）。
    """
    if not disks:
        return None
    hint = (model_hint or "").strip().lower()
    if hint:
        for disk in disks:
            name = (disk.get("name") or "").lower()
            if name and (hint in name or name in hint):
                return disk
    # 退路：第一块真的能读到速率的盘（USB 桥接盘通常连节点都没有）
    for disk in disks:
        if disk.get("read") is not None or disk.get("write") is not None:
            return disk
    return disks[0]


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
