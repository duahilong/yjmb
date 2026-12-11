"""
utils/chipset.py - 芯片组型号识别（厂商安全）

**为什么单独抽一层**：原来 `collectors/motherboard.py` 与 `gui/pages/detail.py`
各有一份「先查 AMD 白名单，再套 `(?:Z|B|H|X)\\d{3}` 正则 → 一律叫 Intel」的逻辑。
AMD 的 B450 / X370 / X870 正好也落在这个正则里，于是被贴成 **「Intel B450」**
——不是「未知」而是**张冠李戴的错误结论**（0.9.3 跨机器审查发现）。

现在的规则：
1. 从文本里扫出所有「字母 + 3 位数字(+E)」候选；
2. 只认**已知型号表**里的候选，按厂商给出结论；
3. 一个都不认识 → 返回 ``None``（让调用方显示「未知」），**绝不猜厂商**。

厂商表按「前缀 + 号段」人工核对过，两张表没有重叠型号。
"""
from __future__ import annotations

import re

#: AMD 芯片组（X/B/A 前缀 + 3 位数字，部分带 E 后缀）
AMD_CHIPSETS = frozenset({
    # AM5
    "X870E", "X870", "X670E", "X670", "B850", "B840", "B650E", "B650", "A620",
    # AM4
    "X570", "X470", "X370", "B550", "B450", "B350", "A520", "A320",
    # AM3+ / 更早
    "X399", "A300",
    # HEDT / 工作站（多字母前缀，单独一条正则扫）
    "TRX40", "WRX80", "WRX90",
})

#: Intel 芯片组（Z/H/B/Q/W/X/C 前缀 + 3 位数字）
INTEL_CHIPSETS = frozenset({
    # 800 系列
    "Z890", "H870", "B860", "Q870", "W880",
    # 700 系列
    "Z790", "H770", "B760", "Q670", "W790", "W680",
    # 600 系列
    "Z690", "H670", "H610", "B660", "Q670", "W680",
    # 500 系列
    "Z590", "H570", "H510", "B560", "Q570",
    # 400 系列
    "Z490", "H470", "H410", "B460", "Q470",
    # 300 系列
    "Z390", "Z370", "H370", "H310", "B365", "B360", "Q370",
    # 200 / 100 系列
    "Z270", "Z170", "H270", "H170", "H110", "B250", "B150", "Q270", "Q170", "Q150",
    # HEDT / 服务器
    "X99", "X79", "C621", "C232", "C236", "C242", "C246",
})

#: 「字母 + 3 位数字 + 可选 E」，不要求词边界（板型名如 ``Z790MPOWER`` 也要能扫出来）
_TOKEN_RE = re.compile(r"([ZXHBAQWC])(\d{3})(E)?")
#: 多字母前缀的型号（AMD HEDT）
_EXTRA_RE = re.compile(r"(TRX40|WRX80|WRX90)")

#: 名字里的商标标记，扫之前先去掉，避免 ``(TM)`` 之类打断匹配
_TRADEMARK = ("(R)", "(TM)", "®", "™")


def _candidates(text: str) -> list[str]:
    upper = str(text).upper()
    for mark in _TRADEMARK:
        upper = upper.replace(mark, "")
    seen: list[str] = []
    for letter, digits, suffix in _TOKEN_RE.findall(upper):
        token = f"{letter}{digits}{suffix}"
        if token not in seen:
            seen.append(token)
    for token in _EXTRA_RE.findall(upper):
        if token not in seen:
            seen.append(token)
    return seen


def lookup(text: str | None) -> tuple[str, str] | None:
    """返回 ``(厂商, 型号)``；一个已知型号都扫不到就返回 ``None``（不猜）。"""
    if not text:
        return None
    for token in _candidates(text):
        if token in AMD_CHIPSETS:
            return "AMD", token
        if token in INTEL_CHIPSETS:
            return "Intel", token
    return None


def infer_from_model(board_model: str | None) -> str | None:
    """从主板型号推断芯片组，如 ``Z790MPOWER`` → ``Intel Z790``。

    扫不到已知型号时返回 ``None``（界面显示「未知」），不再默认贴 Intel。
    """
    found = lookup(board_model)
    return f"{found[0]} {found[1]}" if found else None


def normalize_name(name: str | None) -> str | None:
    """把 pci.ids / WMI 的设备描述归一成「厂商 型号」。

    保留原有的两类特例（``FCH`` / ``LPC`` / ``eSPI``）；都不命中时**原样返回**，
    交给调用方决定怎么显示。
    """
    if not name:
        return None
    text = str(name).strip()
    found = lookup(text)
    if found:
        return f"{found[0]} {found[1]}"
    upper = text.upper()
    if "FCH" in upper:
        return "AMD FCH"
    if "LPC" in upper or "ESPI" in upper:
        return "Intel LPC / eSPI"
    return text
