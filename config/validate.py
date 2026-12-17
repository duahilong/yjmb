"""
config/validate.py - 配置校验与取值强制转换（**单一来源**）

为什么单独一个模块：同一份 ``config.yaml`` 以前被三套逻辑消费
（``config.settings.Settings`` 合并 default.yaml、``gui.prefs`` 只读用户文件、
``gui/worker`` 与 ``core/manager._lhm_batch`` 各自 ``new Settings()``），
三套容错语义不一致，且**没有任何类型校验**——手改成标量/列表会直接抛
``AttributeError`` / ``TypeError``（GUI 是 ``console=False``，表现为"双击没反应"）。

这里提供：
- :func:`validate_config` —— 把任意 YAML 解析结果收敛成「安全的 dict」+ 问题列表；
- :func:`coerce_int` / :func:`coerce_bool` / :func:`coerce_choice` —— 取值时的
  类型与范围强制转换，非法值回默认并报告「被修正过」。

**不改默认值**：默认值仍由 ``Settings`` / ``prefs`` 自己持有，这里只负责校验与转换。
"""
from __future__ import annotations

#: 这些顶层段落必须是键值映射；不是就整段丢弃（并报告问题），绝不猜测。
DICT_SECTIONS = ("display", "output", "collect", "lhm", "gui", "fan_mapping")

_TRUE_WORDS = {"true", "yes", "on", "1"}
_FALSE_WORDS = {"false", "no", "off", "0"}


def validate_config(raw, source: str = "config.yaml") -> tuple[dict, list[str]]:
    """把 YAML 解析结果收敛成安全的 ``dict``，并返回问题列表。

    - 根不是 dict（含 ``None`` 以外的标量/列表）→ 整份丢弃，返回 ``{}``
    - :data:`DICT_SECTIONS` 里的段落不是 dict → 丢弃该段
    - 其它顶层键**原样保留**（不破坏用户自定义内容）

    返回 ``(安全 dict, 问题描述列表)``；问题描述用于 CLI 的 stderr 与 GUI 的提示。
    """
    problems: list[str] = []
    if raw is None:
        return {}, problems
    if not isinstance(raw, dict):
        problems.append(
            f"{source}: 顶层必须是键值映射（实际是 {type(raw).__name__}），已忽略整份配置"
        )
        return {}, problems

    safe: dict = {}
    for key, value in raw.items():
        if key in DICT_SECTIONS and not isinstance(value, dict):
            problems.append(
                f"{source}: 段 '{key}' 必须是键值映射（实际是 {type(value).__name__}），已忽略该段"
            )
            continue
        safe[key] = value
    return safe, problems


def coerce_int(value, default: int, lo: int | None = None,
               hi: int | None = None) -> tuple[int, bool]:
    """转成 int 并夹到 ``[lo, hi]``；返回 ``(值, 是否被修正)``。

    布尔值不算数字（``True`` 会被当成 1，容易掩盖配置写错）。
    """
    corrected = False
    try:
        if isinstance(value, bool):
            raise TypeError("bool 不是整数配置")
        number = int(value)
        if isinstance(value, float) and number != value:
            corrected = True
    except (TypeError, ValueError):
        return default, True

    if lo is not None and number < lo:
        number, corrected = lo, True
    if hi is not None and number > hi:
        number, corrected = hi, True
    return number, corrected


def coerce_bool(value, default: bool) -> tuple[bool, bool]:
    """严格布尔；返回 ``(值, 是否被修正)``。

    只认 ``True``/``False``、``1``/``0`` 与 ``true/false/yes/no/on/off``（大小写不敏感）。
    以前 ``parallel: "false"`` 会因为字符串 truthy 而**关不掉并行**。
    """
    if isinstance(value, bool):
        return value, False
    if isinstance(value, int):
        if value in (0, 1):
            return bool(value), False
        return default, True
    if isinstance(value, str):
        text = value.strip().lower()
        if text in _TRUE_WORDS:
            return True, False
        if text in _FALSE_WORDS:
            return False, False
    return default, True


def coerce_choice(value, choices, default: str) -> tuple[str, bool]:
    """限定取值范围；返回 ``(值, 是否被修正)``。"""
    if isinstance(value, str) and value in choices:
        return value, False
    return default, True
