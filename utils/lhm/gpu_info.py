"""
utils/lhm/gpu_info.py - 从 LHM 快照提取显卡实时指标，并与 WMI 条目配对

**为什么要单独一层**：LHM 的 GPU 节点和 WMI 的 ``Win32_VideoController`` 是两套
独立枚举，只能靠名称 / PCI 标识配对。按列表下标硬配会串号（多卡机器上必错），
所以这里做成可单测的纯函数。

配对优先级：
1. 归一化名称完全相同
2. LHM 标识里的 ``VEN_xxxx&DEV_xxxx`` 与 WMI ``PNPDeviceID`` 相同
3. 同厂商类别下只有唯一候选时才配对，否则放弃（宁缺勿错）

指标取值口径（本机实测，LHM 0.9.6）：
- 负载：只认 ``Load`` 类型下名为 ``GPU Core`` 的传感器。Intel 核显没有这个
  传感器（只有 ``D3D 3D`` 等引擎计数器），语义不同，**不冒充**整体负载。
- 显存：``SmallData`` 下的 ``GPU Memory Total/Used``，LHM 给的是 MB 数值。
  Intel 核显只有 ``D3D Shared Memory``（共享内存），不能当独立显存。
"""
from __future__ import annotations

import re

_MB_NUMERIC = ("GPU Memory Total", "GPU Memory Used")
_LOAD_NAME = "GPU Core"

_VENDOR_BY_TYPE = {
    "GpuNvidia": "nvidia",
    "GpuAmd": "amd",
    "GpuIntel": "intel",
}

_PCI_RE = re.compile(r"VEN_([0-9A-F]{4}).*?DEV_([0-9A-F]{4})", re.IGNORECASE)


def normalize_name(name: str) -> str:
    """归一化显卡名：去掉商标符号与空格，统一小写。

    例：``"NVIDIA GeForce RTX 2080 Ti"`` → ``"nvidiageforcertx2080ti"``
    """
    if not name:
        return ""
    text = str(name).lower()
    text = text.replace("(r)", "").replace("(tm)", "").replace("®", "").replace("™", "")
    return re.sub(r"[^0-9a-z]+", "", text)


def pci_ids(text: str) -> tuple[str, str] | None:
    """从标识字符串里提取 ``(VEN, DEV)``，都是大写十六进制四位。"""
    if not text:
        return None
    match = _PCI_RE.search(str(text))
    if not match:
        return None
    return match.group(1).upper(), match.group(2).upper()


def extract_stats(snapshot) -> list[dict]:
    """把 LHM 快照里的 GPU 节点转成待配对的统计条目。

    Returns:
        [{"type","name","vendor","key","pci","load_pct","vram_used_mb","vram_total_mb"}]
    """
    if snapshot is None or not getattr(snapshot, "available", False):
        return []

    stats = []
    for node in snapshot.nodes("gpu"):
        hardware_type = node.get("type") or ""
        entry = {
            "type": hardware_type,
            "name": node.get("name") or "",
            "vendor": _VENDOR_BY_TYPE.get(hardware_type, ""),
            "key": normalize_name(node.get("name") or ""),
            "pci": pci_ids(node.get("identifier") or ""),
            "load_pct": None,
            "vram_used_mb": None,
            "vram_total_mb": None,
        }
        for sensor in node.get("sensors") or ():
            value = sensor.get("value")
            if value is None:
                continue
            name = sensor.get("name") or ""
            sensor_type = sensor.get("type") or ""
            if sensor_type == "Load" and name == _LOAD_NAME:
                entry["load_pct"] = round(float(value), 1)
            elif sensor_type == "SmallData" and name in _MB_NUMERIC:
                # LHM 这里给的是 MB 数值，不是字节
                mb = int(round(float(value)))
                if name == "GPU Memory Total":
                    entry["vram_total_mb"] = mb
                else:
                    entry["vram_used_mb"] = mb
        stats.append(entry)
    return stats


def match(stats: list[dict], name: str, pnp_device_id: str | None = None,
          vendor_hint: str | None = None) -> dict | None:
    """为一条 WMI 显卡找对应的 LHM 条目。找不到返回 None。

    Args:
        stats: ``extract_stats()`` 的结果
        name: WMI 显卡名
        pnp_device_id: WMI ``PNPDeviceID``，含 ``VEN_/DEV_`` 时用于精确匹配
        vendor_hint: 期望的厂商（``nvidia``/``intel``/``amd``），用于收窄候选
    """
    if not stats:
        return None

    key = normalize_name(name)
    if key:
        for entry in stats:
            if entry["key"] == key:
                return entry

    pci = pci_ids(pnp_device_id or "")
    if pci:
        for entry in stats:
            if entry["pci"] == pci:
                return entry

    # 最后兜底：同厂商唯一候选。多个候选就放弃，避免串号。
    if vendor_hint:
        candidates = [e for e in stats if e["vendor"] == vendor_hint]
        if len(candidates) == 1:
            return candidates[0]
    return None
