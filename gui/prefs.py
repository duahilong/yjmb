"""
gui/prefs.py - GUI 配置读写

与 CLI 共用同一份 config.yaml：

    display:  各类别是否显示（CLI 的 all/brief 也读这里）
    collect:  超时等采集设置
    gui:      仅界面使用的偏好（主题、密度、是否显示空值字段）

**读写都直接操作 YAML 文件**（第三轮审查后改为）：
- 读：统一走 :func:`config.validate.validate_config` —— 根/段不是 dict 就丢弃该段并记问题，
  不再因为手改成标量/列表而抛 ``AttributeError`` / ``TypeError``（GUI 是 console=False，
  以前表现为"双击没反应"）；
- 写：:func:`save_all` **一次读 → 合并 → 一次写**，只替换 ``display`` / ``gui`` / ``collect``
  这几个顶层块，其它内容（注释、其它段落、键顺序）原样保留。
"""
import copy
import re

from config.settings import TIMEOUT_RANGE, get_user_config_path
from config.validate import coerce_bool, coerce_choice, coerce_int, validate_config
from utils.logger import get_logger

logger = get_logger(__name__)

# gui 段默认值
GUI_DEFAULTS = {
    "theme": "system",
    "density": "standard",
    "show_empty": False,
}

_THEME_CHOICES = ("light", "dark", "system")
_DENSITY_CHOICES = ("compact", "standard", "large")

#: 写回时允许整体替换的顶层段落
_MANAGED_SECTIONS = ("display", "gui", "collect")

#: 最近一次读取发现的问题（GUI 可据此提示「config.yaml 某段格式错误，已用默认值」）
_last_problems: list[str] = []

_TOP_LEVEL_KEY = re.compile(r"^([A-Za-z_][A-Za-z0-9_.-]*)\s*:(.*)$")


def config_problems() -> list[str]:
    """最近一次读配置发现的问题（供界面提示）。"""
    return list(_last_problems)


def _load_yaml() -> dict:
    """读用户 config.yaml 并校验；任何结构问题都收敛成「安全的 dict」。"""
    global _last_problems
    path = get_user_config_path()
    raw = None
    try:
        import os

        import yaml

        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                raw = yaml.safe_load(f)
    except Exception:  # noqa: BLE001
        logger.warning("读取 GUI 配置失败，使用默认值")
        _last_problems = [f"{path}: 读取或解析失败，已使用默认值"]
        return {}

    data, problems = validate_config(raw, source=path)
    _last_problems = problems
    for problem in problems:
        logger.warning("配置校验: %s", problem)
    return data


# ---------------------------------------------------------------- 读

def gui_prefs() -> dict:
    """界面偏好（缺项用默认值补齐；已知键做类型收敛）。"""
    prefs = copy.deepcopy(GUI_DEFAULTS)
    gui = _load_yaml().get("gui")
    if isinstance(gui, dict):
        prefs.update(gui)

    theme, _ = coerce_choice(prefs.get("theme"), _THEME_CHOICES, GUI_DEFAULTS["theme"])
    density, _ = coerce_choice(prefs.get("density"), _DENSITY_CHOICES, GUI_DEFAULTS["density"])
    show_empty, _ = coerce_bool(prefs.get("show_empty"), GUI_DEFAULTS["show_empty"])
    prefs.update({"theme": theme, "density": density, "show_empty": show_empty})
    return prefs


def get_gui_prefs() -> dict:
    return gui_prefs()


def display_map() -> dict:
    """各类别的显示开关"""
    from core.constants import ALL_CATEGORIES

    stored = _load_yaml().get("display") or {}
    result = {}
    for cat in ALL_CATEGORIES:
        enabled, _ = coerce_bool(stored.get(cat, True), True)
        result[cat] = enabled
    return result


def get_timeout() -> int:
    """采集超时秒数（与 ``Settings.get_timeout`` 同一套钳制：3~120，非法回 10）。"""
    value = (_load_yaml().get("collect") or {}).get("timeout", 10)
    timeout, _ = coerce_int(value, 10, *TIMEOUT_RANGE)
    return timeout


def get_parallel() -> bool:
    """是否并行采集（严格布尔，``"false"`` 不会再被当成 truthy）。"""
    value = (_load_yaml().get("collect") or {}).get("parallel", True)
    parallel, _ = coerce_bool(value, True)
    return parallel


def enabled_categories() -> list[str]:
    """按 ORDER_MAP 顺序返回已启用的类别。

    注意：返回空列表表示「全部关闭」，调用方必须与 None（全部采集）区分开。
    """
    from core.constants import ALL_CATEGORIES

    shown = display_map()
    return [cat for cat in ALL_CATEGORIES if shown.get(cat, True)]


# ---------------------------------------------------------------- 写

def _split_blocks(text: str) -> list[tuple[str | None, list[str]]]:
    """把 YAML 文本切成 ``(顶层键或 None, 行列表)``；None 表示文件头/尾部杂项。"""
    blocks: list[tuple[str | None, list[str]]] = []
    current_key: str | None = None
    current_lines: list[str] = []
    for line in text.splitlines():
        match = _TOP_LEVEL_KEY.match(line)
        if match and not line[:1].isspace():
            blocks.append((current_key, current_lines))
            current_key = match.group(1)
            current_lines = [line]
        else:
            current_lines.append(line)
    blocks.append((current_key, current_lines))
    return blocks


def _render_block(key: str, payload: dict) -> list[str]:
    """把一个顶层段落渲染成 YAML 行（保持 payload 的键顺序）。"""
    import yaml

    text = yaml.safe_dump(
        {key: payload},
        allow_unicode=True,
        sort_keys=False,
        default_flow_style=False,
    )
    return text.rstrip("\n").splitlines()


def _write_sections(path: str, data: dict, sections) -> bool:
    """只替换 ``sections`` 里的顶层块，其余文本（注释/其它段落）原样保留。

    文本无法切成顶层块时（例如文件根是标量/列表）回退到整份重写。
    """
    import os

    import yaml

    existing = ""
    newline = "\n"
    if os.path.exists(path):
        with open(path, "r", encoding="utf-8", newline="") as f:
            existing = f.read()
        newline = "\r\n" if "\r\n" in existing else "\n"

    blocks = _split_blocks(existing)
    has_block = any(key for key, _ in blocks)
    has_content = any(
        line.strip() and not line.lstrip().startswith("#")
        for _, lines in blocks
        for line in lines
    )
    if existing and has_content and not has_block:
        # 根不是键值映射：无法做块级替换，整份重写（此时原内容本来就非法）
        with open(path, "w", encoding="utf-8") as f:
            yaml.safe_dump(data, f, allow_unicode=True, sort_keys=False,
                           default_flow_style=False)
        return True

    managed = set(sections)
    out_lines: list[str] = []
    seen: set[str] = set()
    for key, lines in blocks:
        if key in managed:
            if key in seen:      # 重复键：只保留第一次出现的那一块
                continue
            seen.add(key)
            out_lines.extend(_render_block(key, data.get(key) or {}))
        else:
            out_lines.extend(lines)
    for key in sections:
        if key not in seen:
            out_lines.extend(_render_block(key, data.get(key) or {}))

    text = newline.join(out_lines)
    if not text.endswith(newline):
        text += newline
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text)
    return True


def save_all(values: dict) -> bool:
    """**一次读 → 合并 → 一次写**。

    ``values`` 形如 ``{"display": {...}, "gui": {...}, "collect": {...}}``；
    每个段落是「合并进现有段落」而不是整体替换，未知键不会被抹掉。
    """
    data = _load_yaml()
    sections = []
    for section, payload in (values or {}).items():
        if section not in _MANAGED_SECTIONS or not isinstance(payload, dict):
            continue
        current = data.get(section)
        if not isinstance(current, dict):
            current = {}
        current.update(payload)
        data[section] = current
        sections.append(section)

    path = get_user_config_path()
    try:
        return _write_sections(path, data, sections)
    except Exception:  # noqa: BLE001
        logger.exception("写入 GUI 配置失败")
        return False


def set_gui_prefs(values: dict) -> bool:
    """批量写入 gui 段，保留其它顶层配置。"""
    return save_all({"gui": dict(values or {})})


def set_gui_pref(key: str, value) -> bool:
    """写入单个界面偏好"""
    return save_all({"gui": {key: value}})


def set_display(categories: dict) -> bool:
    """写入各类别的显示开关"""
    return save_all({"display": {cat: bool(enabled) for cat, enabled in categories.items()}})


def set_timeout(seconds: int) -> bool:
    return save_all({"collect": {"timeout": int(seconds)}})


def set_parallel(enabled: bool) -> bool:
    return save_all({"collect": {"parallel": bool(enabled)}})
