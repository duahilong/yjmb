"""Fluent 2 hardware overview page.

The page keeps the large-type overview layout while showing every collected
device.  Category cards are clickable and emit their stable category key so the
shell can navigate to the matching detail page.
"""
from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import QEvent, QObject, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QFrame, QHBoxLayout, QLabel, QScrollArea, QSizePolicy, QVBoxLayout, QWidget,
)

from core.constants import CATEGORY_LABELS
from core.manager import CollectResult
from gui import theme, values
from gui.components import (Card, DeviceGroupCard, InfoBar, MetricCard, ResponsiveGrid, StatusPill)


_LEFT_CATEGORIES = ("cpu", "memory", "gpu", "storage")
_RIGHT_CATEGORIES = ("os", "motherboard", "network", "audio")
_DEVICE_CATEGORIES = frozenset({
    "memory", "gpu", "storage", "network", "audio",
})


def _text(record, key: str, default: str = values.MISSING) -> str:
    """Read one scalar field without leaking None into the UI."""
    if not isinstance(record, dict):
        return default
    value = record.get(key)
    if value is None or value == "":
        return default
    return values.human(value)


def _field(record, key: str) -> str:
    value = record.get(key) if isinstance(record, dict) else None
    return values.field_value(key, value)


def _join(*parts) -> str:
    kept = []
    for part in parts:
        if part is None:
            continue
        text = str(part).strip()
        if text and text != values.MISSING:
            kept.append(text)
    return " · ".join(kept)


def _count(value, unit: str) -> str:
    if value is None or value == "":
        return values.MISSING
    return f"{values.human(value)} {unit}"


def _cl(record) -> str:
    value = _text(record, "CL")
    return values.MISSING if value == values.MISSING else f"CL {value}"


def _capacity_text(value) -> str:
    """Format a GB value, switching to TB for large disks."""
    if value is None or value == "":
        return values.MISSING
    try:
        number = float(value)
    except (TypeError, ValueError):
        return values.human(value)
    if number >= 1024:
        return f"{number / 1024:.2f}".rstrip("0").rstrip(".") + " TB"
    return f"{number:.1f}".rstrip("0").rstrip(".") + " GB"


def _sum_capacity(records: list[dict]) -> float | None:
    """有效容量求和；**一个有效值都没有时返回 None**。

    以前无条件累加 0，容量没读到时汇总成「0 GB」，和「缺值统一显示 —」的口径相反。
    """
    total = 0.0
    found = False
    for record in records:
        try:
            total += float(record.get("容量_GB"))
        except (TypeError, ValueError):
            continue
        found = True
    return total if found else None


def _sum_used(records: list[dict]) -> float:
    total = 0.0
    for record in records:
        try:
            used, _total = values.disk_usage(record)
            total += used
        except (TypeError, ValueError):
            continue
    return total


def _status_kind(status) -> str:
    text = "" if status is None else str(status).strip()
    if not text or text in ("未知", "未知状态"):
        return "off"
    if any(word in text for word in (
        "未连接", "断开", "停用", "禁用", "不存在", "故障", "失败",
    )):
        return "off"
    if any(word in text for word in (
        "已连接", "活动", "正常", "运行", "已启用", "OK",
    )):
        return "ok"
    return "warn"


def _search_value(value) -> str:
    """Flatten collector data for case-insensitive overview search."""
    if value is None:
        return ""
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if str(key).startswith("_"):
                continue
            parts.append(values.field_label(str(key)))
            parts.append(_search_value(item))
        return " ".join(parts)
    if isinstance(value, (list, tuple)):
        return " ".join(_search_value(item) for item in value)
    return values.human(value)


def _matches(query: str, text: str) -> bool:
    query = query.strip().casefold()
    if not query:
        return True
    lowered = text.casefold()
    if query in lowered:
        return True
    compact_query = "".join(query.split())
    return bool(compact_query) and compact_query in "".join(lowered.split())


def _error_lines(errors) -> list[str]:
    lines = []
    for error in errors or []:
        if isinstance(error, dict):
            module = error.get("模块") or error.get("category") or "未知类别"
            module = CATEGORY_LABELS.get(str(module), str(module))
            message = error.get("错误") or error.get("message") or str(error)
            lines.append(f"{module}：{message}")
        else:
            lines.append(str(error))
    return lines


def _warning_lines(warnings) -> list[str]:
    lines = []
    for warning in warnings or []:
        if isinstance(warning, dict):
            message = warning.get("警告") or warning.get("message") or str(warning)
            lines.append(str(message))
        else:
            lines.append(str(warning))
    return lines


def _clear_layout(layout) -> None:
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()


def _plain_labels(widget: QWidget) -> None:
    for label in widget.findChildren(QLabel):
        label.setTextFormat(Qt.TextFormat.PlainText)


class _ClickRelay(QObject):
    """Forward clicks from a card's labels and rows to the page signal."""

    def __init__(self, target: QWidget, category: str,
                 callback: Callable[[str], None]):
        super().__init__(target)
        self.target = target
        self.category = category
        self.callback = callback

    def eventFilter(self, watched, event):  # noqa: N802 - Qt API
        if (event.type() == QEvent.Type.MouseButtonRelease
                and event.button() == Qt.MouseButton.LeftButton):
            self.callback(self.category)
            event.accept()
            return True
        if (event.type() == QEvent.Type.KeyPress and watched is self.target
                and event.key() in (
                    Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space,
                )):
            self.callback(self.category)
            event.accept()
            return True
        return super().eventFilter(watched, event)


def _bind_clickable(widget: QWidget, category: str,
                    callback: Callable[[str], None]) -> None:
    relay = getattr(widget, "_overview_click_relay", None)
    if relay is None:
        relay = _ClickRelay(widget, category, callback)
        widget._overview_click_relay = relay  # type: ignore[attr-defined]
    else:
        relay.category = category
        relay.callback = callback

    label = CATEGORY_LABELS.get(category, category)
    widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
    widget.setCursor(Qt.CursorShape.PointingHandCursor)
    widget.setToolTip(f"点击查看{label}详情")
    widget.setAccessibleName(f"{label}，点击查看详情")
    widget.installEventFilter(relay)
    for child in widget.findChildren(QWidget):
        child.installEventFilter(relay)
        child.setCursor(Qt.CursorShape.PointingHandCursor)
        child.setToolTip(f"点击查看{label}详情")


class _ClickableDeviceGroupCard(DeviceGroupCard):
    def __init__(self, key: str, callback: Callable[[str], None], parent=None):
        super().__init__(CATEGORY_LABELS.get(key, key), key, "", parent)
        self._category_key = key
        self._click_callback = callback
        self.summary_label.setWordWrap(True)
        _bind_clickable(self, key, callback)

    def set_devices(self, devices: list[tuple[str, str, str]]) -> None:
        super().set_devices(devices)
        _plain_labels(self)
        # Long part numbers must wrap instead of forcing the panel wider than
        # its viewport.  Ignoring horizontal size hints keeps the 14–15px type.
        for label in self.findChildren(QLabel):
            if label.objectName() == "deviceName":
                label.setMinimumWidth(0)
                label.setSizePolicy(
                    QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
                )
            elif label.objectName() == "deviceSpec":
                label.setMinimumWidth(0)
                label.setSizePolicy(
                    QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred
                )
        self.summary_label.setMinimumWidth(0)
        _bind_clickable(self, self._category_key, self._click_callback)


class _GroupPanel(QWidget):
    """Compact overview column; the page owns the only vertical scroll area."""

    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        # 本地 QSS 用的是 ID 选择器 ``QWidget#groupPanel``，必须设 objectName；
        # 以前只设了 property("role")，那条样式永远匹配不到（审查发现）。
        self.setObjectName("groupPanel")
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(theme.sp(8))

        header = QHBoxLayout()
        header.setSpacing(theme.sp(8))
        heading = QLabel(title)
        heading.setObjectName("sectionTitle")
        header.addWidget(heading)
        header.addStretch(1)
        self.summary_label = QLabel()
        self.summary_label.setObjectName("muted")
        self.summary_label.setAlignment(
            Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
        )
        header.addWidget(self.summary_label)
        root.addLayout(header)

        self._cards_layout = QVBoxLayout()
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(theme.sp(8))
        root.addLayout(self._cards_layout)
        root.addStretch(1)

    def set_cards(self, cards: list[DeviceGroupCard]) -> None:
        """按新顺序摆放卡片；**还在用的卡片直接复用**，只删除真正不要的。

        旧实现每次都 ``_clear_layout`` + ``deleteLater``，于是页面每渲染一次
        就要把 8 张卡全部重建（实测 11.5ms/次）。现在配合页面侧的按类别缓存，
        只有内容真的变了的类别才会新建卡片。
        """
        keep = {id(card) for card in cards}
        while self._cards_layout.count():
            item = self._cards_layout.takeAt(0)
            widget = item.widget()
            if widget is None:
                continue
            if id(widget) in keep:
                continue          # 先全部取出，稍后按新顺序加回
            widget.hide()
            widget.deleteLater()

        for card in cards:
            self._cards_layout.addWidget(card)
            card.show()
        if not cards:
            empty = QLabel("暂无类别数据")
            empty.setObjectName("muted")
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setContentsMargins(0, theme.sp(16), 0, theme.sp(16))
            self._cards_layout.addWidget(empty)
        self.summary_label.setText(
            f"{len(cards)} 个类别" if cards else "暂无类别"
        )


class OverviewPage(QWidget):
    """Large-type, two-column summary of all collected hardware."""

    category_selected = Signal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("overviewPage")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)

        self._data: dict = {}
        self._errors: list = []
        self._warnings: list[str] = []
        self._elapsed = 0.0
        self._has_result = False

        # 实时 CPU 采样（gui/live_cpu.py 推送）
        from collections import deque

        self._cpu_history: deque = deque(maxlen=60)
        self._live_load: float | None = None
        self._live_temp: float | None = None
        # 温度读数命中的传感器名（不是 ``CPU Package`` 时界面要如实标注）
        self._live_temp_source: str | None = None
        self._live_fan: float | None = None
        self._live_power: float | None = None
        self._live_sensor_error: str = ""

        # 内存卡片的实时数据（与 CPU 共用同一条采样）
        self._mem_history: deque = deque(maxlen=60)
        self._live_mem_load: float | None = None
        self._live_mem_temps: list = []
        # SPD 里认识的内存条数量：>0 却没温度 = 内存条本身没有热敏电阻
        self._live_dimm_count: int | None = None
        # 是否采过 memory 组（None = 没采）；采过才谈得上“有没有温度”
        self._live_mem_has_dimm: bool | None = None
        # 内存条节点里是否存在 DIMM 温度传感器（哪怕读不出值）
        self._live_mem_temp_expected: bool = False
        self._live_is_admin: bool = True
        # 具体原因（由 utils/lhm/driver_status 给出）
        self._live_sensor_hint: str = "温度传感器不可读"
        # 主板组的实时风扇/温度（同一张快照里顺带取的，不需要额外开销）
        self._live_board_rows: list = []

        # 显卡卡片的实时数据（占用曲线 + 温度/风扇 + 显存百分比）
        self._gpu_history: deque = deque(maxlen=60)
        self._live_gpu_name: str = ""
        self._live_gpu_load: float | None = None
        self._live_gpu_temp: float | None = None
        self._live_gpu_fan: float | None = None
        self._live_gpu_vram: float | None = None
        # 占用读数的来源："core" = 显卡核心负载；"d3d" = 核显只有 D3D 3D 计数器
        self._live_gpu_load_source: str | None = None
        # 采样线程给过显卡读数了吗（None = 还没给；False = 给了但没有独显）
        self._live_gpu_seen: bool | None = None
        # 采样线程是否已经给过任何传感器读数（用于区分「还没读到」和「读不到」）
        self._live_sensors_seen: bool = False

        # 存储卡片的实时数据（活动率大数字 + 读/写双曲线 + 温度）
        self._disk_read_history: deque = deque(maxlen=60)
        self._disk_write_history: deque = deque(maxlen=60)
        # 大数字：这块盘的**空间占用率**（LHM ``Load`` / ``Used Space``）
        self._live_disk_used: float | None = None
        # 采样线程给过存储帧了吗（决定能不能拿静态分区占用兜底）
        self._live_storage_seen: bool = False
        # 给过帧但一块盘都没有（VM / 无 SMART / storage 组没开成）
        self._live_storage_empty: bool = False
        self._live_disk_temp: float | None = None
        self._live_disk_read: float | None = None
        self._live_disk_write: float | None = None
        # 显示的是不是 C: 所在的那块盘（False = 退到了别的盘，界面要写明）
        self._live_disk_is_system: bool | None = None
        # 同型号多块盘、只能按顺序挑第一块时为 True（界面要说明）
        self._live_disk_ambiguous: bool = False
        self._pending: list[str] = []
        self._query = ""
        self._closed = False
        # 类别卡片缓存：category → (内容签名, 卡片)。签名没变就不重建卡片。
        self._panel_cards: dict[str, tuple[tuple, "_ClickableDeviceGroupCard"]] = {}

        self._build_ui()
        self._apply_local_style()
        self._render()

    # ------------------------------------------------------------ public API

    def live_board_rows(self) -> list[tuple[str, str]]:
        """主板组的实时传感器行（风扇转速 + SuperIO 温度），给详情页用。"""
        return list(self._live_board_rows)

    #: 页面被重建（保存设置 / 换主题）时要接管的实时读数
    _LIVE_STATE_FIELDS = (
        "_live_load", "_live_temp", "_live_temp_source", "_live_fan",
        "_live_power", "_live_sensor_error",
        "_live_mem_load", "_live_mem_temps", "_live_dimm_count", "_live_mem_has_dimm",
        "_live_mem_temp_expected", "_live_is_admin",
        "_live_sensor_hint", "_live_board_rows",
        "_live_gpu_name", "_live_gpu_load", "_live_gpu_temp", "_live_gpu_fan",
        "_live_gpu_vram", "_live_gpu_load_source",
        "_live_gpu_seen", "_live_sensors_seen",
        "_live_disk_used", "_live_disk_temp", "_live_disk_read",
        "_live_disk_write", "_live_disk_is_system", "_live_disk_ambiguous",
        "_live_storage_seen", "_live_storage_empty",
    )
    _LIVE_HISTORIES = ("_cpu_history", "_mem_history", "_gpu_history",
                       "_disk_read_history", "_disk_write_history")

    def adopt_live_state(self, old) -> None:
        """从被替换掉的旧页面接管实时读数与曲线。

        保存设置会重建页面；不接管的话曲线清零、卡片回到占位，用户会以为
        实时监控坏了（0.9.3 审查发现的缺陷）。
        """
        if old is None or old is self:
            return
        for name in self._LIVE_STATE_FIELDS:
            if hasattr(old, name):
                setattr(self, name, getattr(old, name))
        for name in self._LIVE_HISTORIES:
            source = getattr(old, name, None)
            target = getattr(self, name, None)
            if source is not None and target is not None:
                target.clear()
                target.extend(source)
        try:
            self._render_metrics()
        except Exception:  # pragma: no cover - 渲染失败不影响接管
            pass

    def set_result(self, result: CollectResult) -> None:
        if result is None:
            self.clear_result()
            return
        self._data = dict(getattr(result, "data", {}) or {})
        self._errors = list(getattr(result, "errors", []) or [])
        warnings = list(getattr(result, "warnings", []) or [])
        for record in self._data.values():
            warnings.extend(values.warnings(record))
        self._warnings = []
        seen_warnings = set()
        for warning in warnings:
            key = str(warning)
            if key not in seen_warnings:
                seen_warnings.add(key)
                self._warnings.append(warning)
        try:
            self._elapsed = float(getattr(result, "elapsed_seconds", 0.0) or 0.0)
        except (TypeError, ValueError):
            self._elapsed = 0.0
        self._has_result = True
        self._pending = []
        self._closed = False
        self._render()

    def update_category(self, name: str, data) -> None:
        if data is None:
            self._data.pop(name, None)
        elif isinstance(data, dict):
            self._data[name] = dict(data)
        elif isinstance(data, list):
            field = values.list_field(name) or "设备列表"
            self._data[name] = {field: data}
        else:
            return
        self._pending = [item for item in self._pending if item != name]
        self._closed = False
        self._render()

    def set_pending(self, categories: list[str] | None) -> None:
        pending = list(categories or [])
        if pending:
            # A new collection invalidates diagnostics from the previous run,
            # while already displayed hardware data remains visible.
            self._errors = []
            self._warnings = []
            self._elapsed = 0.0
            self._has_result = False
            self._closed = False
        self._pending = pending
        self._render()

    def set_search(self, query: str) -> None:
        query = query or ""
        if query == self._query:
            return
        self._query = query
        self._render()

    def clear_result(self) -> None:
        self._data = {}
        self._errors = []
        self._warnings = []
        self._elapsed = 0.0
        self._has_result = False
        self._pending = []
        self._closed = True
        self._render()

    def show_error(self, message: str) -> None:
        """Compatibility hook for collection-level failures from the shell."""
        if not message:
            return
        self._errors.append({"模块": "采集", "错误": str(message)})
        self._pending = []
        self._closed = False
        self._render()

    # ------------------------------------------------------------ UI construction

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self._scroll = QScrollArea()
        self._scroll.setObjectName("overviewScroll")
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAsNeeded
        )

        self._content = QWidget()
        self._content.setObjectName("overviewContent")
        self._content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        content_layout = QVBoxLayout(self._content)
        self._content_layout = content_layout
        content_layout.setContentsMargins(
            theme.sp(24), theme.sp(16), theme.sp(24), theme.sp(20)
        )
        content_layout.setSpacing(theme.sp(10))

        header = QVBoxLayout()
        header.setSpacing(theme.sp(5))
        summary_row = QHBoxLayout()
        summary_row.setSpacing(theme.sp(12))

        self._host_summary = QLabel()
        self._host_summary.setObjectName("pageSubtitle")
        self._host_summary.setWordWrap(True)
        summary_row.addWidget(self._host_summary, 1)

        self._status_pill = StatusPill("暂无数据", "off")
        self._status_pill.setAlignment(
            Qt.AlignmentFlag.AlignCenter | Qt.AlignmentFlag.AlignVCenter
        )
        summary_row.addWidget(self._status_pill, 0, Qt.AlignmentFlag.AlignTop)
        header.addLayout(summary_row)

        self._meta_label = QLabel()
        self._meta_label.setObjectName("overviewMeta")
        self._meta_label.setWordWrap(True)
        header.addWidget(self._meta_label)
        content_layout.addLayout(header)

        self._alerts_scroll = QScrollArea()
        self._alerts_scroll.setObjectName("alertsScroll")
        self._alerts_scroll.setWidgetResizable(True)
        self._alerts_scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._alerts_scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff
        )
        self._alerts_scroll.setMaximumHeight(theme.sp(132))
        self._alerts_host = QWidget()
        self._alerts_host.setObjectName("alertsHost")
        self._alerts_layout = QVBoxLayout(self._alerts_host)
        self._alerts_layout.setContentsMargins(0, 0, 0, 0)
        self._alerts_layout.setSpacing(theme.sp(8))
        self._alerts_scroll.setWidget(self._alerts_host)
        self._alerts_scroll.hide()
        content_layout.addWidget(self._alerts_scroll)

        # 指标卡**永远一行四列**，窗口拉到最小（960×640）也不折行。
        # 依据：窗口最小宽 960 时内容区实测 764px → 单卡 (764 - 3×gap12) / 4 ≈ 182px，
        # 所以卡片最小宽必须 ≤ 182（MetricCard 里设的是 sp(160)），否则会被挤出可视区。
        # min_item_width 在 fixed_columns 模式下不参与列数计算，只作兜底。
        metrics_row = ResponsiveGrid(min_item_width=theme.sp(160), max_columns=4,
                                     even_columns=True, fixed_columns=4)
        self._metric_cards: dict[str, MetricCard] = {}
        metric_specs = (
            ("cpu", "cpu", "处理器", False),
            ("memory", "memory", "内存", True),
            ("gpu", "gpu", "显卡", False),
            ("storage", "storage", "存储", True),
        )
        for category, icon, title, has_progress in metric_specs:
            card = MetricCard(
                icon,
                title,
                "—",
                "暂无数据",
                progress=0.0 if has_progress else None,
                progress_label="使用率 —" if has_progress else "",
                # CPU / 内存 / 显卡三张卡都画实时曲线，参数收在右上角
                chart=(category in ("cpu", "memory", "gpu")),
                meta_in_header=(category in ("cpu", "memory", "gpu", "storage")),
                # 存储卡是读 / 写双曲线（共用自适应纵轴）
                dual_chart=(category == "storage"),
            )
            card.setProperty("category", category)
            _plain_labels(card)
            _bind_clickable(card, category, self.category_selected.emit)
            self._metric_cards[category] = card
        metrics_row.set_items(self._metric_cards.values())
        content_layout.addWidget(metrics_row)
        self._metrics_row = metrics_row

        # 左右面板：宽到能放下两列就并排，窄了就上下堆叠
        panels_row = ResponsiveGrid(min_item_width=theme.sp(380), max_columns=2,
                                    gap=theme.sp(14))
        self._left_panel = _GroupPanel("核心硬件")
        self._right_panel = _GroupPanel("系统与外设")
        panels_row.set_items([self._left_panel, self._right_panel])
        content_layout.addWidget(panels_row)
        self._panels_row = panels_row

        self._empty_card = Card()
        self._empty_card.setMinimumHeight(theme.sp(220))
        empty_layout = self._empty_card.layout()
        empty_layout.addStretch(1)
        self._empty_title = QLabel()
        self._empty_title.setObjectName("emptyTitle")
        self._empty_title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_title.setWordWrap(True)
        empty_layout.addWidget(self._empty_title)
        self._empty_detail = QLabel()
        self._empty_detail.setObjectName("pageSubtitle")
        self._empty_detail.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._empty_detail.setWordWrap(True)
        empty_layout.addWidget(self._empty_detail)
        empty_layout.addStretch(1)
        self._empty_card.hide()
        content_layout.addWidget(self._empty_card)
        content_layout.addStretch(1)

        self._scroll.setWidget(self._content)
        root.addWidget(self._scroll)

    def _apply_local_style(self) -> None:
        # Keep overview typography at the Fluent large-type sizes even though
        # some shared component object names default to a more compact 13px.
        self.setStyleSheet(f"""
            QWidget#overviewPage, QWidget#overviewContent, QWidget#groupPanel {{
                background-color: {theme.P['layer']};
            }}
            QLabel#pageTitle {{
                font-size: {theme.sp(28)}px; font-weight: 600; color: {theme.P['text']};
            }}
            QLabel#pageSubtitle, QLabel#overviewBody {{
                font-size: {theme.sp(15)}px; color: {theme.P['text2']};
            }}
            QLabel#overviewMeta {{
                font-size: {theme.sp(14)}px; color: {theme.P['text2']};
            }}
            QLabel#sectionTitle {{
                font-size: {theme.sp(18)}px; font-weight: 600; color: {theme.P['text']};
            }}
            QLabel#emptyTitle {{
                font-size: {theme.sp(18)}px; font-weight: 600; color: {theme.P['text']};
            }}
            QLabel#metricLabel, QLabel#metricSubtitle {{
                font-size: {theme.sp(14)}px; color: {theme.P['text2']};
            }}
            QLabel#metricValue {{
                font-size: {theme.sp(30)}px; font-weight: 600; color: {theme.P['text']};
            }}
            QLabel#cardTitle {{
                font-size: {theme.sp(15)}px; font-weight: 600; color: {theme.P['text']};
            }}
            QLabel#deviceName {{
                font-size: {theme.sp(14)}px; color: {theme.P['text']};
            }}
            QLabel#deviceSpec, QLabel#muted {{
                font-size: {theme.sp(13)}px; color: {theme.P['text2']};
            }}
            QLabel#statusPill {{
                font-size: {theme.sp(14)}px; font-weight: 600;
            }}
        """)

    # ------------------------------------------------------------ rendering

    def _render(self) -> None:
        self._render_header()
        self._render_alerts()
        self._render_metrics()
        self._render_panels()
        QTimer.singleShot(0, self._fit_content)

    def _fit_content(self) -> None:
        self._content_layout.activate()
        self._content.setMinimumHeight(self._content_layout.sizeHint().height())

    def _record(self, category: str):
        record = self._data.get(category)
        if isinstance(record, list):
            return {values.list_field(category) or "设备列表": record}
        return record if isinstance(record, dict) else None

    def _render_header(self) -> None:
        motherboard = self._record("motherboard") or {}
        os_record = self._record("os") or {}
        board_name = _join(
            _text(motherboard, "厂商"), _text(motherboard, "型号")
        ) or "主板 —"
        os_name = _text(os_record, "系统名称", "系统 —")
        self._host_summary.setText(f"{board_name} · {os_name}")

        elapsed = f"{self._elapsed:.2f} 秒" if self._has_result else "—"
        self._meta_label.setText(
            f"耗时 {elapsed} · 错误 {len(self._errors)} · 警告 {len(self._warnings)}"
        )

        if self._pending:
            self._status_pill.setText(f"正在采集 {len(self._pending)} 类")
            self._status_pill.set_kind("off")
        elif self._errors:
            self._status_pill.setText("采集完成 · 有错误")
            self._status_pill.set_kind("err")
        elif self._warnings:
            self._status_pill.setText("采集完成 · 有警告")
            self._status_pill.set_kind("warn")
        elif self._closed:
            self._status_pill.setText("已关闭全部类别")
            self._status_pill.set_kind("off")
        elif any(self._data.values()):
            self._status_pill.setText("采集完成")
            self._status_pill.set_kind("ok")
        else:
            self._status_pill.setText("暂无数据")
            self._status_pill.set_kind("off")

    def _render_alerts(self) -> None:
        _clear_layout(self._alerts_layout)
        messages = []
        errors = _error_lines(self._errors)
        warnings = _warning_lines(self._warnings)
        if errors:
            messages.append((
                f"采集错误（{len(errors)}）\n" + "\n".join(
                    f"• {line}" for line in errors
                ),
                "err",
            ))
        if warnings:
            messages.append((
                f"采集警告（{len(warnings)}）\n" + "\n".join(
                    f"• {line}" for line in warnings
                ),
                "warn",
            ))
        for message, kind in messages:
            bar = InfoBar(message, kind)
            bar.message_label.setTextFormat(Qt.TextFormat.PlainText)
            self._alerts_layout.addWidget(bar)
        self._alerts_layout.addStretch(1)
        self._alerts_scroll.setVisible(bool(messages))

    def _render_metrics(self) -> None:
        self._render_cpu_metric()
        self._render_memory_metric()
        self._render_gpu_metric()
        self._render_storage_metric()

    def _metric_fallback(self, category: str, pending_text: str) -> tuple[str, str]:
        """实时读数还没有时的占位。

        四张指标卡**只显示传感器读数**，不再先显示静态文本（显存容量、
        磁盘块数之类）再切过去 —— 那样首屏会闪一下没用的信息。

        采样线程报过错误（缺 psutil / 传感器起不来）时直接把原因写出来，
        不能永远停在「正在读取传感器…」让用户以为还在慢慢读。
        """
        if category in self._pending:
            return "…", pending_text
        if self._live_sensor_error:
            return "—", self._live_sensor_error
        return "—", "正在读取传感器…"

    def _render_cpu_metric(self) -> None:
        """CPU 卡片显示实时占用 + 温度/风扇 + 占用曲线。

        占用来自 ``LiveCpuWorker``（psutil，每秒）；温度与风扇来自同线程里
        每 3 秒一次的 LHM 刷新。读数都由 ``_on_live_cpu`` 塞进实例字段，
        这里在「采集完成」时把卡片刷新一次，保证状态文本一致。
        """
        card = self._metric_cards["cpu"]
        load = self._live_load
        if load is None:
            value, subtitle = self._metric_fallback("cpu", "正在等待采样")
            card.set_data(value, subtitle, history=list(self._cpu_history))
            return

        card.set_data(
            f"{load:.0f}%",
            self._cpu_live_subtitle(load),
            history=list(self._cpu_history),
        )

    def _cpu_live_subtitle(self, load: float) -> str:
        """温度 · 风扇 · 功耗（读不到时给出原因，而不是编 0）。

        用紧凑写法（``46 °C · 1327 RPM · 38 W``）而不是
        ``温度 46 °C · 风扇 1327 RPM``：标签只有卡片标题行剩下的那点宽度，
        带上「温度 / 风扇」两个词在 1440 宽度下就会被省略号截掉。
        """
        parts = []
        if self._live_temp is not None:
            temp_text = f"{self._live_temp:.0f} °C"
            source = getattr(self, "_live_temp_source", None)
            if source and source != "CPU Package":
                # 不是标准命名（如 AMD 的 Core (Tctl/Tdie)）→ 如实标注来源
                temp_text = f"{temp_text}（{source}）"
            parts.append(temp_text)
        if self._live_fan is not None:
            parts.append(f"{self._live_fan:.0f} RPM")
        if self._live_power is not None:
            parts.append(f"{self._live_power:.0f} W")
        if self._live_temp is None and not self._live_sensors_seen:
            return "正在读取传感器…"
        if self._live_temp is None:
            # 没有温度就是异常状态：必须说清原因（缺驱动 / 缺权限 / 传感器不可读）。
            # 只有功耗（常见于未装 PawnIO 驱动的机器）不能让用户看到孤零零的
            # 「0 W」以为程序坏了。
            if self._live_sensor_error:
                return self._live_sensor_error
            if not self._live_is_admin:
                return "需管理员权限"
            if parts:
                parts.append(self._live_sensor_hint)
                return " · ".join(parts)
            return self._live_sensor_hint
        if parts:
            return " · ".join(parts)
        if self._live_sensor_error:
            return self._live_sensor_error
        return "需管理员权限" if not self._live_is_admin else self._live_sensor_hint

    def _on_live_cpu(self, payload: dict) -> None:
        """接收后台采样：更新 CPU 与内存两张卡。"""
        # 内存部分先处理：即使 CPU 的 load 暂时取不到，内存也该更新
        self._on_live_memory(payload)
        self._on_live_gpu(payload)
        self._on_live_storage(payload)

        if payload.get("sensors_ready"):
            self._live_sensors_seen = True

        # 传感器字段**键存在就赋值（含 None）**：读不到就清零，
        # 不能让掉线前的旧温度/转速继续挂在卡片上。
        if "board_rows" in payload:
            self._live_board_rows = payload.get("board_rows") or []
        if "temp" in payload:
            self._live_temp = payload.get("temp")
        if "temp_source" in payload:
            self._live_temp_source = payload.get("temp_source")
        if "fan" in payload:
            self._live_fan = payload.get("fan")
        if "power" in payload:
            self._live_power = payload.get("power")

        load = payload.get("load")
        if load is None:
            card = self._metric_cards.get("cpu")
            if card is not None:
                value, subtitle = self._metric_fallback("cpu", "正在等待采样")
                card.set_data(value, subtitle, history=list(self._cpu_history))
            return
        # LHM 没温度/风扇时它的负载也可能恒为 0，此时上面算的 psutil 负载更可信
        # （payload["load"] 本来就是 psutil 的结果，这里只是确保不被覆盖）
        self._live_load = float(load)
        self._cpu_history.append(self._live_load)

        card = self._metric_cards.get("cpu")
        if card is not None:
            card.set_data(
                f"{self._live_load:.0f}%",
                self._cpu_live_subtitle(self._live_load),
                history=list(self._cpu_history),
            )

    def _on_live_cpu_error(self, message: str) -> None:
        self._live_sensor_error = message
        card = self._metric_cards.get("cpu")
        if card is not None:
            card.set_data(
                f"{self._live_load:.0f}%" if self._live_load is not None else "—",
                self._cpu_live_subtitle(self._live_load or 0.0),
                history=list(self._cpu_history),
            )

    def _render_memory_metric(self) -> None:
        """内存卡片：与 CPU 卡同一套样式——占用百分比 + 右上角 DIMM 温度 + 曲线。

        容量/通道信息留在左侧「核心硬件」列表；这张卡只做实时监控。
        """
        card = self._metric_cards["memory"]
        if self._live_mem_load is None:
            value, subtitle = self._metric_fallback("memory", "正在等待采样")
            card.set_data(value, subtitle, history=list(self._mem_history))
            return
        card.set_data(
            f"{self._live_mem_load:.0f}%",
            self._memory_live_subtitle(),
            history=list(self._mem_history),
        )

    def _memory_live_subtitle(self) -> str:
        """每根内存条一个温度，有几根显示几根；读不到就说清原因。

        三种“没有温度”要分开，否则用户会被误导：

        | 情况 | 显示 |
        |---|---|
        | 有待机温度 | ``A 33.0 °C · B 31.8 °C``（能可靠对上通道时），否则 ``DIMM #0 33.0 °C`` |
        | SPD 读到了内存条，但它没有热敏电阻 | 「内存条无温度传感器」 |
        | SPD 读到了内存条，温度条目存在但读不出值（没提权/驱动） | 「内存温度需管理员权限」 |
        | 根本没采 SPD（`lhm.memory_spd: false`） | 留空 |
        """
        temps = self._live_mem_temps or []
        if temps:
            labels = self._memory_temp_labels(temps)
            parts = []
            for position, item in enumerate(temps):
                label = labels[position] if position < len(labels) else ""
                value = f"{item['value']:.1f} °C"
                parts.append(f"{label} {value}".strip() if label else value)
            return " · ".join(parts)
        if self._live_sensor_error:
            return self._live_sensor_error
        if self._live_mem_load is None:
            return ""
        # 从未采过 SPD：不提温度（memory_spd=false 时就是这样，避免误导）
        if not self._live_mem_has_dimm:
            return ""
        if not self._live_dimm_count:
            # 采到了 memory 组却没有内存条节点：不是权限问题就是 SPD 读失败
            return "内存条信息需管理员权限" if not self._live_is_admin else "未读到内存 SPD"
        if self._live_mem_temp_expected:
            # 节点里有 DIMM 温度条目，但值读不出来 → 多半是没权限/缺驱动
            return "内存温度需管理员权限" if not self._live_is_admin else "内存温度不可读（需 PawnIO 驱动）"
        return "内存条无温度传感器"

    def _memory_temp_labels(self, temps: list[dict]) -> list[str]:
        """给每个温度配标签：能可靠对上通道就用通道（``A`` / ``B``），否则用 LHM 编号。

        通道标签来自静态采集里每根内存条的插槽名（``DIMM_A1`` → 通道 A），按顺序
        和 LHM 的 DIMM 配对。**顺序配对是约定、不是硬件事实**，所以只有「静态条数
        与实时温度条数一致、且每根都有插槽名」时才用它；任何对不上的情况
        （混合有/无热敏电阻、某根读不出值、静态数据还没到）一律退回 LHM 自己的
        编号（``DIMM #2``）—— 编号是硬件事实，不会标错。
        """
        if not temps:
            return []
        dimm_labels = []
        for item in temps:
            name = str((item or {}).get("name") or "").strip()
            if not name:
                index = (item or {}).get("index")
                name = f"DIMM #{index}" if index is not None else ""
            dimm_labels.append(name)
        try:
            record = self._data.get("memory") if isinstance(self._data, dict) else None
            sticks = values.items(record, "memory") if isinstance(record, dict) else []
            if len(sticks) != len(temps):
                return dimm_labels
            labels = []
            for stick in sticks:
                slot = values.memory_slot_label(stick.get("插槽") if isinstance(stick, dict) else None)
                # memory_slot_label 返回「通道 A」，这里只留字母
                labels.append(slot.replace("通道", "").strip() or "")
            if any(not label for label in labels):
                return dimm_labels
            return labels
        except Exception:  # pragma: no cover - 静态数据异常不应影响实时卡片
            return dimm_labels

    def _on_live_memory(self, payload: dict) -> None:
        """从同一条采样里更新内存卡片。"""
        # 键存在就赋值（**包括 None**）：采样线程掉线时会把传感器项清成
        # None，界面必须跟着清零，否则会继续显示旧值。键不存在（旧 payload /
        # 测试桩）就不动。
        if "memory_load" in payload:
            load = payload.get("memory_load")
            self._live_mem_load = float(load) if load is not None else None
            if self._live_mem_load is not None:
                self._mem_history.append(self._live_mem_load)
        if "memory_temps" in payload:
            self._live_mem_temps = payload.get("memory_temps") or []
        if "dimm_count" in payload:
            count = payload.get("dimm_count")
            self._live_dimm_count = int(count) if count is not None else None
        if "mem_spd_sampled" in payload:
            sampled = payload.get("mem_spd_sampled")
            self._live_mem_has_dimm = bool(sampled) if sampled is not None else None
        if "mem_temp_expected" in payload:
            self._live_mem_temp_expected = bool(payload.get("mem_temp_expected"))
        if "is_admin" in payload and payload.get("is_admin") is not None:
            self._live_is_admin = bool(payload["is_admin"])
        if payload.get("sensor_hint"):
            self._live_sensor_hint = str(payload["sensor_hint"])

        card = self._metric_cards.get("memory")
        if card is None:
            return
        card.set_data(
            f"{self._live_mem_load:.0f}%" if self._live_mem_load is not None else "—",
            self._memory_live_subtitle(),
            history=list(self._mem_history),
        )

    def _render_gpu_metric(self) -> None:
        """显卡卡片：只显示实时读数（占用 + 温度/风扇/显存 + 曲线）。

        传感器读数没到之前显示占位，**不显示静态的显存容量/型号** ——
        用户要求首屏直接进入传感器信息，不要先闪一下静态文本。
        """
        card = self._metric_cards["gpu"]
        if self._live_gpu_load is None:
            value, subtitle = self._metric_fallback("gpu", "正在采集显卡")
            card.set_data(value, subtitle, history=list(self._gpu_history))
            return
        card.set_data(
            f"{self._live_gpu_load:.0f}%",
            self._gpu_live_subtitle(),
            history=list(self._gpu_history),
        )

    def _gpu_live_subtitle(self) -> str:
        """温度 · 风扇 · 显存占用百分比（读不到就不写，不编 0）。

        核显没有 ``GPU Core`` 负载，占用数取自 ``D3D 3D``，这时加「3D 负载」
        标注 —— 它是 3D 渲染负载，不是整卡占用率，不能混为一谈。
        """
        parts = []
        if self._live_gpu_load_source == "d3d":
            parts.append("3D 负载")
        if self._live_gpu_temp is not None:
            parts.append(f"{self._live_gpu_temp:.0f} °C")
        if self._live_gpu_fan is not None:
            parts.append(f"{self._live_gpu_fan:.0f} RPM")
        if self._live_gpu_vram is not None:
            parts.append(f"显存 {self._live_gpu_vram:.0f}%")
        if parts:
            return " · ".join(parts)
        if not self._live_sensors_seen:
            return "正在读取传感器…"
        if self._live_sensor_error:
            return self._live_sensor_error
        return "传感器不可读"

    def _on_live_gpu(self, payload: dict) -> None:
        """从同一条采样里更新显卡卡片（三态：正在读取 / 未检测到 / 有读数）。"""
        card = self._metric_cards.get("gpu")
        ready = bool(payload.get("sensors_ready"))

        if "gpu_name" in payload:
            name = payload.get("gpu_name")
            self._live_gpu_name = str(name) if name else ""
            self._live_gpu_seen = name is not None
        if "gpu_load_source" in payload:
            source = payload.get("gpu_load_source")
            self._live_gpu_load_source = str(source) if source else None

        # 键存在就赋值（含 None）：掉线后不能继续显示旧的温度/显存
        for key, attr in (
            ("gpu_temp", "_live_gpu_temp"),
            ("gpu_fan", "_live_gpu_fan"),
            ("gpu_vram_pct", "_live_gpu_vram"),
            ("gpu_load", "_live_gpu_load"),
        ):
            if key not in payload:
                continue
            value = payload.get(key)
            setattr(self, attr, float(value) if value is not None else None)
        if self._live_gpu_load is not None:
            self._gpu_history.append(self._live_gpu_load)

        if card is None:
            return

        if self._live_gpu_load is None:
            # 区分「还没开传感器」和「开了但这台机器没有显卡节点」
            if ready and not self._live_gpu_name:
                card.set_data("—", "未检测到显卡", history=list(self._gpu_history))
            else:
                value, subtitle = self._metric_fallback("gpu", "正在采集显卡")
                card.set_data(value, subtitle, history=list(self._gpu_history))
            return

        card.set_data(
            f"{self._live_gpu_load:.0f}%",
            self._gpu_live_subtitle(),
            history=list(self._gpu_history),
        )

    def _render_storage_metric(self) -> None:
        """存储卡片：大数字 = 这块盘的**空间占用率**，底部读/写双曲线，右上角温度。

        读数没到之前显示占位，不显示静态文本（容量/块数）。

        **静态兜底只在"从未收到实时帧"时允许**（``_live_storage_seen`` 为假）：
        实时帧已经说过「没有盘 / 读不到」之后再回落成静态分区占用，就会出现
        「33% + 温度不可读」这种自相矛盾的卡片（审查发现）。回落时副标题固定写
        「静态分区占用」，不假装是实时读数。
        """
        card = self._metric_cards["storage"]
        used = self._live_disk_used
        if used is None:
            if self._live_storage_seen:
                subtitle = ("未检测到存储传感器" if self._live_storage_empty
                            else "空间占用率不可读")
                card.set_data("—", subtitle,
                              history=list(self._disk_read_history),
                              history2=list(self._disk_write_history))
                return
            used = self._static_disk_used_percent()
            if used is None:
                value, subtitle = self._metric_fallback("storage", "正在采集存储")
                card.set_data(value, subtitle, history=list(self._disk_read_history),
                              history2=list(self._disk_write_history))
                return
            card.set_data(
                f"{used:.0f}%",
                "静态分区占用",
                history=list(self._disk_read_history),
                history2=list(self._disk_write_history),
            )
            return
        card.set_data(
            f"{used:.0f}%",
            self._storage_live_subtitle(),
            history=list(self._disk_read_history),
            history2=list(self._disk_write_history),
        )

    def _static_disk_used_percent(self) -> float | None:
        """LHM 没给 ``Used Space`` 时，用静态采集里 C: 盘的分区已用/总计兜底。"""
        try:
            record = self._record("storage")
            hint = self._system_disk_model().lower()
            for disk in values.items(record, "storage"):
                if not isinstance(disk, dict):
                    continue
                model = str(disk.get("型号") or "").lower()
                if hint and model and hint not in model and model not in hint:
                    continue
                used = 0.0
                total = 0.0
                for part in disk.get("分区") or ():
                    if not isinstance(part, dict):
                        continue
                    try:
                        used += float(part.get("已用_GB") or 0)
                        total += float(part.get("总计_GB") or 0)
                    except (TypeError, ValueError):
                        continue
                if total > 0:
                    return used / total * 100.0
        except Exception:  # pragma: no cover - 静态数据异常不应影响卡片
            return None
        return None

    def _storage_live_subtitle(self) -> str:
        """右上角：温度（没有就不显示）；不显示盘符 / 卷标 / 型号。

        但**匹配可信度必须说清**：显示的不是 C: 所在盘时标「非系统盘」，
        同型号多盘只能按顺序挑时标「同型号第 1 块」——否则用户会把这块盘的
        读写/温度当成系统盘的（0.9.3 跨机器审查发现）。
        """
        parts = []
        if self._live_disk_temp is not None:
            parts.append(f"{self._live_disk_temp:.0f} °C")
        if self._live_disk_ambiguous:
            parts.append("同型号第 1 块")
        elif self._live_disk_is_system is False:
            parts.append("非系统盘")
        if parts:
            return " · ".join(parts)
        if not self._live_sensors_seen:
            return "正在读取传感器…"
        if self._live_sensor_error:
            return self._live_sensor_error
        return "温度不可读"

    def _system_disk_info(self) -> tuple[str, float | None]:
        """静态采集里 C: 所在物理盘的 ``(型号, 容量_GB)``（找不到返回 ``("", None)``）。"""
        try:
            record = self._record("storage")
            for disk in values.items(record, "storage"):
                if not isinstance(disk, dict):
                    continue
                for part in disk.get("分区") or ():
                    if not isinstance(part, dict):
                        continue
                    letter = str(part.get("盘符") or "").strip().upper()
                    if letter.startswith("C"):
                        capacity = disk.get("容量_GB")
                        try:
                            capacity = float(capacity) if capacity else None
                        except (TypeError, ValueError):
                            capacity = None
                        return str(disk.get("型号") or "").strip(), capacity
        except Exception:  # pragma: no cover - 静态数据异常不应影响实时卡片
            return "", None
        return "", None

    def _system_disk_model(self) -> str:
        """静态采集里 C: 所在物理盘的型号（找不到返回空串）。"""
        return self._system_disk_info()[0]

    def _on_live_storage(self, payload: dict) -> None:
        """从同一条采样里更新存储卡片（默认显示 C: 所在物理盘）。"""
        card = self._metric_cards.get("storage")
        ready = bool(payload.get("sensors_ready"))

        if "storage_disks" not in payload:
            return
        self._live_storage_seen = True
        disks = payload.get("storage_disks") or []
        if not disks:
            # 开了传感器但一块盘都没有（VM / 无 SMART / storage 组没开成）
            self._live_storage_empty = True
            self._live_disk_used = None
            self._live_disk_temp = None
            if card is not None and ready:
                card.set_data("—", "未检测到存储传感器",
                              history=list(self._disk_read_history),
                              history2=list(self._disk_write_history))
            return

        from utils.lhm import storage_live

        self._live_storage_empty = False
        model, capacity = self._system_disk_info()
        disk = storage_live.pick_disk(disks, model, capacity_hint=capacity)
        if disk is None:
            return

        # 匹配可信度由 pick_disk 给出（不再用界面自己那套子串判断）
        self._live_disk_is_system = bool(disk.get("matched"))
        self._live_disk_ambiguous = bool(disk.get("ambiguous"))

        temp = disk.get("temp")
        self._live_disk_temp = float(temp) if temp is not None else None
        read = disk.get("read")
        write = disk.get("write")
        self._live_disk_read = float(read) if read is not None else None
        self._live_disk_write = float(write) if write is not None else None
        # 两条曲线**必须等长**：只往有值的那条追加会让横坐标错位，
        # 看起来就像另一条"没有数据"。读不到时补 0。
        self._disk_read_history.append(self._live_disk_read or 0.0)
        self._disk_write_history.append(self._live_disk_write or 0.0)

        used = disk.get("used_space")
        self._live_disk_used = float(used) if used is not None else None

        if card is None:
            return
        shown = self._live_disk_used
        if shown is None:
            shown = self._static_disk_used_percent()
        if shown is None:
            value, subtitle = self._metric_fallback("storage", "正在采集存储")
            card.set_data(value, subtitle, history=list(self._disk_read_history),
                          history2=list(self._disk_write_history))
            return
        card.set_data(
            f"{shown:.0f}%",
            self._storage_live_subtitle(),
            history=list(self._disk_read_history),
            history2=list(self._disk_write_history),
        )

    def _card_signature(self, category: str) -> tuple:
        """决定一张类别卡片内容的因素：数据、是否采集中、搜索词。"""
        record = self._record(category)
        return (repr(record) if record is not None else None,
                category in self._pending,
                self._query)

    def _cached_category_card(self, category: str):
        """内容没变就复用上次的卡片（省掉重建控件 + findChildren + 事件过滤器）。"""
        signature = self._card_signature(category)
        cached = self._panel_cards.get(category)
        if cached is not None and cached[0] == signature:
            return cached[1]
        card = self._build_category_card(category)
        if card is None:
            self._panel_cards.pop(category, None)
            return None
        self._panel_cards[category] = (signature, card)
        return card

    def _render_panels(self) -> None:
        left_cards = []
        right_cards = []
        for category in _LEFT_CATEGORIES:
            card = self._cached_category_card(category)
            if card is not None:
                left_cards.append(card)
        for category in _RIGHT_CATEGORIES:
            card = self._cached_category_card(category)
            if card is not None:
                right_cards.append(card)

        self._left_panel.set_cards(left_cards)
        self._right_panel.set_cards(right_cards)
        has_cards = bool(left_cards or right_cards)
        self._panels_row.setEnabled(has_cards)
        for panel in self._panels_row.items():
            panel.setVisible(has_cards)

        if has_cards:
            self._empty_card.hide()
            return

        self._empty_card.show()
        if self._closed:
            title = "已关闭全部类别"
            detail = "请在设置中启用类别后重新采集。"
        elif self._query.strip() and any(self._data.values()):
            title = "未找到匹配内容"
            detail = f"没有与“{self._query.strip()}”匹配的硬件信息。"
        elif self._errors:
            title = "采集失败"
            detail = "请查看上方错误信息，然后重新采集。"
        elif self._pending:
            title = "正在采集"
            detail = "硬件信息采集完成后将显示在这里。"
        else:
            title = "暂无采集数据"
            detail = "请点击刷新按钮开始采集。"
        self._empty_title.setText(title)
        self._empty_detail.setText(detail)

    # ------------------------------------------------------------ category cards

    def _build_category_card(self, category: str) -> _ClickableDeviceGroupCard | None:
        record = self._record(category)
        pending = category in self._pending
        if record is None and not pending:
            return None

        if not record:
            if not pending:
                return None
            summary = "采集中"
            devices = [("正在采集…", "", "off")]
        else:
            summary, devices = self._category_content(category, record)
            if not devices:
                summary = _join(summary, "采集中" if pending else "")
                devices = [("正在采集…" if pending else "暂无数据", summary, "off")]
                summary = "采集中" if pending else "暂无数据"
            elif pending:
                summary = _join(summary, "采集中")

        query = self._query.strip()
        if query:
            category_text = (
                f"{CATEGORY_LABELS.get(category, category)} {category} {summary}"
            )
            if _matches(query, category_text):
                pass
            elif category in _DEVICE_CATEGORIES:
                raw_devices = values.items(record, category)
                if len(raw_devices) == len(devices):
                    devices = [
                        device for device, raw in zip(devices, raw_devices)
                        if _matches(
                            query,
                            f"{device[0]} {device[1]} {_search_value(raw)}",
                        )
                    ]
                else:
                    devices = [
                        device for device in devices
                        if _matches(query, f"{device[0]} {device[1]}")
                    ]
                if not devices:
                    return None
                summary = f"{len(devices)} 个匹配"
            else:
                if not _matches(query, _search_value(record)):
                    return None
                summary = "1 个匹配"

        card = _ClickableDeviceGroupCard(category, self.category_selected.emit)
        card.set_summary(summary)
        card.set_devices(devices)
        return card

    @staticmethod
    def _category_content(category: str, record: dict) -> tuple[str, list[tuple[str, str, str]]]:
        if category == "cpu":
            summary = _join(
                _count(record.get("核心数"), "核"),
                _count(record.get("线程数"), "线程"),
            ) or "处理器"
            # spec 只放补充信息：summary 已经显示在卡片右上角，
            # 再拼一遍就会出现「24 核 · 24 线程」重复两行的观感。
            spec = _join(_field(record, "基础频率_MHz"))
            return summary, [(_text(record, "名称", "处理器"), spec, "ok")]

        if category == "os":
            summary = _text(record, "系统架构", "系统信息")
            username = _text(record, "用户名")
            spec = _join(
                _field(record, "版本号"),
                f"用户 {username}" if username != values.MISSING else "",
            )
            return summary, [(_text(record, "系统名称", "操作系统"), spec, "ok")]

        if category == "motherboard":
            bios = _field(record, "BIOS_版本")
            bios_date = _field(record, "BIOS_日期")
            summary = _text(record, "芯片组", "") or (
                f"BIOS {bios}" if bios != values.MISSING else "主板信息"
            )
            name = _join(_text(record, "厂商"), _text(record, "型号")) or "主板"
            # BIOS 版本 + 出厂日期：查"固件要不要更新"时最常看的就是日期。
            # 「UEFI 支持」不再放进来：Win10/11 机器几乎全是 UEFI，属于冗余信息，
            # 而且这一列很窄（右列约 330px），三个字段会折成三行很难看。
            # 只有真的跑在传统 BIOS 上时才提示，那才是用户需要知道的异常情况。
            bios_text = ""
            if bios != values.MISSING:
                bios_text = f"BIOS {bios}" if bios_date == values.MISSING else (
                    f"BIOS {bios}（{bios_date}）"
                )
            legacy = _field(record, "UEFI")
            legacy_text = "传统 BIOS" if legacy not in (values.MISSING, "支持", "True", "是") else ""
            spec = _join(bios_text, legacy_text)
            return summary, [(name, spec, "ok")]

        if category == "memory":
            sticks = values.items(record, "memory")
            summary = _join(
                _field(record, "总容量_GB"), _text(record, "通道模式")
            ) or _count(len(sticks), "条内存")
            devices = []
            for index, stick in enumerate(sticks, start=1):
                name = values.memory_device_name(stick, index)
                spec = _join(
                    _field(stick, "容量_GB"),
                    _field(stick, "频率_MHz"),
                    _cl(stick),
                )
                devices.append((name, spec, "ok"))
            if not devices and record:
                devices = [("暂无内存条信息", summary, "off")]
            return summary, devices

        if category == "gpu":
            gpus = values.items(record, "gpu")
            dedicated = sum(
                1 for gpu in gpus if _text(gpu, "类型") in ("独显", "独立")
            )
            integrated = sum(
                1 for gpu in gpus if _text(gpu, "类型") == "核显"
            )
            if len(gpus) > 1:
                unknown = len(gpus) - dedicated - integrated
                parts = [f"{len(gpus)} 张", f"独显 {dedicated}", f"核显 {integrated}"]
                if unknown:
                    # 类型没读到的不算进「独显 0 / 核显 0」，否则看起来像没有显卡
                    parts.append(f"未知 {unknown}")
                summary = " · ".join(parts)
            else:
                summary = _join(_count(len(gpus), "张"), _text(gpus[0], "类型")) \
                    if gpus else "0 张"
            devices = [
                (
                    _text(gpu, "名称", f"显卡 {index}"),
                    _join(_field(gpu, "显存_MB"), _text(gpu, "类型")),
                    _status_kind(gpu.get("状态")),
                )
                for index, gpu in enumerate(gpus, start=1)
            ]
            return summary, devices

        if category == "storage":
            disks = values.items(record, "storage")
            summary = _join(
                _count(len(disks), "块磁盘"), _capacity_text(_sum_capacity(disks))
            ) or "0 块磁盘"
            devices = [
                (
                    _text(disk, "型号", f"磁盘 {index}"),
                    _join(
                        _field(disk, "容量_GB"),
                        _text(disk, "接口"),
                        _text(disk, "类型"),
                    ),
                    "ok",
                )
                for index, disk in enumerate(disks, start=1)
            ]
            return summary, devices

        if category == "network":
            adapters = values.items(record, "network")
            connected = sum(
                1 for adapter in adapters
                if _status_kind(adapter.get("状态")) == "ok"
            )
            summary = f"{connected} / {len(adapters)} 已连接"
            devices = [
                (
                    _text(adapter, "名称", f"网卡 {index}"),
                    _join(
                        _text(adapter, "类型"),
                        _field(adapter, "速率_Gbps"),
                        _text(adapter, "状态"),
                    ),
                    _status_kind(adapter.get("状态")),
                )
                for index, adapter in enumerate(adapters, start=1)
            ]
            return summary, devices

        if category == "audio":
            devices_data = values.items(record, "audio")
            summary = _count(len(devices_data), "个设备")
            devices = [
                (
                    _text(device, "名称", f"音频设备 {index}"),
                    _join(_text(device, "位置"), _text(device, "状态")),
                    _status_kind(device.get("状态")),
                )
                for index, device in enumerate(devices_data, start=1)
            ]
            return summary, devices

        return category, []
