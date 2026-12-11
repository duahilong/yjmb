"""
utils/lhm/gpu_live.py - 从 LHM 快照提取显卡的实时读数

总览「显卡」卡片要的三样东西（0.9.4）：

| 指标 | LHM 传感器 | 备注 |
|---|---|---|
| 占用率 | ``Load`` / ``GPU Core`` | 独显才有；核显没有，只有 D3D 引擎计数器 |
| 温度 | ``Temperature`` / ``GPU Core`` | 缺失时退到 ``GPU Hot Spot`` |
| 风扇转速 | ``Fan`` / ``GPU Fan N`` | 多风扇求和；0 RPM 是「风扇停转」，如实显示 |
| 显存占用百分比 | ``Load`` / ``GPU Memory`` | 缺失时用 ``SmallData`` 的 Used / Total 算 |

## 选哪一块显卡

用户要求：**有独显就显示独显，没有独显才退而求其次显示核显能显示的东西**。
所以按下面的分数挑节点，而不是「没有 ``GPU Core`` 就整块放弃」：

| 信号 | 分 | 为什么 |
|---|---|---|
| 有 ``SmallData`` / ``GPU Memory Total``（自带显存） | +3 | 独显的硬标志，核显用系统内存、没有这一项 |
| 有 ``Load`` / ``GPU Core`` | +2 | 能直接给出显卡占用 |
| 有 ``Fan`` 传感器 | +1 | 独显才有自己的风扇 |

同分取第一块。选中之后**能读什么读什么**：

- 独显：四样都齐；
- 核显：没有 ``GPU Core`` 时用 ``Load`` / ``D3D 3D`` 当占用，但会在结果里标
  ``load_source="d3d"`` —— 那是「3D 渲染负载」，不是整卡占用，界面据此加标注，
  不把它冒充成显卡占用率；显存/风扇没有就不显示。
"""
from __future__ import annotations

# 分数权重（见模块 docstring）
_SCORE_OWN_VRAM = 3
_SCORE_CORE_LOAD = 2
_SCORE_FAN = 1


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
    """第一个类型与名字都匹配的传感器值（读不到返回 None）。"""
    for sensor in sensors:
        if sensor.get("type") != sensor_type:
            continue
        if (sensor.get("name") or "").strip() != name:
            continue
        value = _number(sensor.get("value"))
        if value is not None:
            return value
    return None


def _has(sensors, sensor_type: str, name: str) -> bool:
    """传感器**存在且有值**才算（只看存在会把「节点在但读数全 null」当成独显）。"""
    for sensor in sensors:
        if sensor.get("type") != sensor_type:
            continue
        if (sensor.get("name") or "").strip() != name:
            continue
        if _number(sensor.get("value")) is not None:
            return True
    return False


def _score(sensors) -> int:
    score = 0
    if _has(sensors, "SmallData", "GPU Memory Total"):
        score += _SCORE_OWN_VRAM
    if _has(sensors, "Load", "GPU Core"):
        score += _SCORE_CORE_LOAD
    if any(sensor.get("type") == "Fan" and _number(sensor.get("value")) is not None
           for sensor in sensors):
        score += _SCORE_FAN
    return score


def rank_gpu_nodes(nodes) -> list[dict]:
    """按「独显优先」给节点排序（分数高的在前；同分保持枚举顺序）。"""
    scored = [(_score(_sensors_of(node)), index, node)
              for index, node in enumerate(nodes)]
    scored.sort(key=lambda item: (-item[0], item[1]))
    return [node for _, _, node in scored]


def pick_gpu_node(nodes) -> dict | None:
    """按「独显优先」挑一块显卡节点；一个节点都没有返回 None。"""
    ranked = rank_gpu_nodes(nodes)
    return ranked[0] if ranked else None


def extract_gpu_live(snapshot) -> dict | None:
    """返回 ``{"name","discrete","load","load_source","temp","fan","vram_pct",...}``。

    没有显卡节点时返回 ``None``。各字段读不到就是 ``None``（不是 0），
    由界面决定怎么解释。``discrete`` 表示这块卡是否自带显存（独显）。
    """
    if snapshot is None or not getattr(snapshot, "available", False):
        return None
    try:
        nodes = list(snapshot.nodes("gpu"))
    except Exception:  # pragma: no cover
        return None
    if not nodes:
        return None

    ranked = rank_gpu_nodes(nodes)
    if not ranked:  # pragma: no cover - nodes 非空时不会发生
        return None

    # 选中的那块可能「节点在、读数全 null」（驱动被禁 / 无 PawnIO），
    # 这时退到下一块能读到的卡，而不是把整张卡片判成不可读。
    fallback = None
    for candidate in ranked:
        data = _extract_node(candidate)
        if fallback is None:
            fallback = data
        if any(data.get(key) is not None
               for key in ("load", "temp", "fan", "vram_pct")):
            return data
    return fallback


def _extract_node(chosen) -> dict:
    sensors = _sensors_of(chosen)
    discrete = _has(sensors, "SmallData", "GPU Memory Total")  # 有值才算独显

    load = _find(sensors, "Load", "GPU Core")
    load_source = "core" if load is not None else None
    if load is None:
        # 核显：只有 D3D 引擎计数器。用 3D 那一路当参考，但如实标注来源
        load = _find(sensors, "Load", "D3D 3D")
        load_source = "d3d" if load is not None else None

    temp = _find(sensors, "Temperature", "GPU Core")
    if temp is None:
        temp = _find(sensors, "Temperature", "GPU Hot Spot")

    fan_total = 0.0
    fan_seen = False
    for sensor in sensors:
        if sensor.get("type") != "Fan":
            continue
        value = _number(sensor.get("value"))
        if value is None:
            continue
        fan_seen = True
        fan_total += value

    vram_pct = _find(sensors, "Load", "GPU Memory")
    vram_used = _find(sensors, "SmallData", "GPU Memory Used")
    vram_total = _find(sensors, "SmallData", "GPU Memory Total")
    if vram_pct is None and vram_used is not None and vram_total:
        vram_pct = vram_used / vram_total * 100.0

    return {
        "name": (chosen.get("name") or "").strip(),
        "discrete": discrete,
        "load": load,
        "load_source": load_source,
        "temp": temp,
        "fan": fan_total if fan_seen else None,
        "vram_pct": vram_pct,
        "vram_used": vram_used,
        "vram_total": vram_total,
    }
