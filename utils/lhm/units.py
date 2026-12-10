"""
utils/lhm/units.py - LHM 数值的单位归一化

**为什么必须有这一层**：LHM 的 ``SensorType`` 只说明语义大类，不保证数值尺度。
本机实测到的三种情况：

1. ``Load`` 类型里混着功率：NVIDIA 的 ``GPU Power`` / ``GPU Board Power``
   SensorType 是 Load、单位标 %，实际是瓦特数。
2. ``Data`` / ``SmallData`` 尺度不一：内存节点 ``Memory Used`` 是 **GB 数值**
   （17.774），NVIDIA 显存 ``GPU Memory Total`` 是 **MB 数值**（11264）。
3. 存储的 ``Data Read/Written``、``Total/Free Space`` 都是 **GB 数值**，
   而 ``Throughput`` 是真正的字节/秒。

所以换算规则按 ``(类别, 传感器类型, 传感器名)`` 精确匹配，匹配不到就按类型
默认单位**原样返回**，绝不猜测。新增硬件时如果值明显不对，先来这里加规则。
"""
from __future__ import annotations

GIB = 1024 ** 3
MIB = 1024 ** 2

# (类别, 类型, 名称正则) → 换算。名称用 startswith 前缀匹配即可覆盖
# "D3D Copy" 这类重名项不涉及换算，所以不需要正则。
_AS_GB = {
    # 内存节点：LHM 给的是 GB 数值
    ("memory", "Data", "Memory Used"),
    ("memory", "Data", "Memory Available"),
    # 存储节点：LHM 给的是 GB 数值
    ("storage", "Data", "Total Space"),
    ("storage", "Data", "Free Space"),
    ("storage", "Data", "Data Read"),
    ("storage", "Data", "Data Written"),
}

# 这些值本来就是 MB 数值，换算成字节
_AS_MB = {
    ("gpu", "SmallData", "GPU Memory Total"),
    ("gpu", "SmallData", "GPU Memory Used"),
    ("gpu", "SmallData", "GPU Memory Free"),
    ("gpu", "SmallData", "D3D Dedicated Memory Used"),
    ("gpu", "SmallData", "D3D Shared Memory Used"),
    ("gpu", "SmallData", "D3D Shared Memory Total"),
    ("gpu", "SmallData", "D3D Shared Memory Free"),
}

# LHM 把功率塞进了 Load 类型
_WATT_IN_LOAD = {
    ("gpu", "Load", "GPU Power"),
    ("gpu", "Load", "GPU Board Power"),
}

# 统一的展示单位
_UNIT_OVERRIDES = {
    "bytes": "B",
    "watts": "W",
}


def normalize(category: str, sensor_type: str, name: str, value, unit: str):
    """返回 ``(单位, 数值)``。

    无法确定尺度时原样返回传入的单位与数值，调用方据此展示而不做假设。
    """
    if value is None:
        return unit, value

    key = (category, sensor_type, name)

    if key in _WATT_IN_LOAD:
        return _UNIT_OVERRIDES["watts"], value

    if key in _AS_GB:
        return _UNIT_OVERRIDES["bytes"], round(value * GIB, 1)

    if key in _AS_MB:
        return _UNIT_OVERRIDES["bytes"], round(value * MIB, 1)

    return unit, value


def to_gb(value_bytes) -> float | None:
    """字节 → GB（二进制，与项目现有 _GB 字段口径一致）"""
    if value_bytes is None:
        return None
    return round(value_bytes / GIB, 1)


def to_mb(value_bytes) -> int | None:
    """字节 → MB"""
    if value_bytes is None:
        return None
    return int(round(value_bytes / MIB))
