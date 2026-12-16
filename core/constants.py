"""
core/constants.py - 全局共享常量

避免 VERSION、排序权重、brief 字段等在多处重复定义。
"""

def _pyproject_version() -> str | None:
    """从项目根的 ``pyproject.toml`` 读 ``[project].version``（与打包用的来源一致）。

    打包后的 EXE 里没有 pyproject.toml，会返回 ``None``，交给下面的回退值。
    用正则而不是 tomllib：项目声明支持 Python 3.10（tomllib 要 3.11+）。
    """
    try:
        import pathlib
        import re

        root = pathlib.Path(__file__).resolve().parent.parent
        text = (root / "pyproject.toml").read_text(encoding="utf-8")
        match = re.search(r'^\s*version\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
        return match.group(1).strip() if match else None
    except Exception:
        return None


def _metadata_version() -> str | None:
    try:
        from importlib.metadata import version as _pkg_version

        return _pkg_version("hwinfo")
    except Exception:
        return None


# 工具版本号：pyproject.toml（与 EXE 版本资源同源）→ 包元数据 → 硬编码回退。
# **回退值必须与 pyproject.toml 保持一致**：EXE 里没有 pyproject.toml 也没有 dist-info，
# 一定走回退值（左下角版本号与「关于」页显示的就是它）。
VERSION = _pyproject_version() or _metadata_version() or "0.9.3.1"

# 模块显示排序权重
ORDER_MAP = {
    "os": 10,
    "motherboard": 20,
    "cpu": 30,
    "memory": 40,
    "gpu": 50,
    "storage": 60,
    "network": 70,
    "audio": 80,
}

# 所有可用的硬件类别（按 order 排序）
ALL_CATEGORIES = sorted(ORDER_MAP.keys(), key=lambda k: ORDER_MAP[k])

# 类别中文显示名（CLI/GUI 共用）
CATEGORY_LABELS = {
    "os": "操作系统",
    "motherboard": "主板",
    "cpu": "处理器",
    "memory": "内存",
    "gpu": "显卡",
    "storage": "存储",
    "network": "网络",
    "audio": "音频",
}

# brief 模式：顶层字段过滤
BRIEF_FIELDS_MAP = {
    "os": ["系统名称", "版本号", "系统架构"],
    "motherboard": ["厂商", "型号", "BIOS_版本"],
    "cpu": ["名称", "核心数", "线程数", "基础频率_MHz"],
    "memory": ["总容量_GB", "已用插槽", "通道模式"],
    "gpu": [],           # 列表型，由 ITEM_BRIEF_FIELDS_MAP 控制
    "storage": [],
    "network": [],
    "audio": [],
}

# brief 模式：列表型数据中每个项的字段过滤
ITEM_BRIEF_FIELDS_MAP = {
    "memory": ["插槽", "厂商", "容量_GB", "类型", "频率_MHz", "CL", "电压_V"],
    "gpu": ["名称", "显存_MB", "驱动版本"],
    "storage": ["型号", "类型", "容量_GB"],
    "network": ["名称", "驱动版本"],
    "audio": ["名称", "驱动版本"],
}











