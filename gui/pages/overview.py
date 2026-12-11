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
    "memory", "gpu", "storage", "network", "audio", "monitor",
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


def _sum_capacity(records: list[dict]) -> float:
    total = 0.0
    for record in records:
        try:
            total += float(record.get("容量_GB") or 0)
        except (TypeError, ValueError):
            continue
    return total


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
        "已连接", "连接", "活动", "正常", "运行", "已启用", "OK",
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
        self.setProperty("role", "groupPanel")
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
        _clear_layout(self._cards_layout)
        for card in cards:
            self._cards_layout.addWidget(card)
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
        # 传感器“降级”：有功耗但没温度/风扇（缺 PawnIO 驱动等）
        self._live_sensor_degraded: bool = False
        # 具体原因（由 utils/lhm/driver_status 给出）
        self._live_sensor_hint: str = "温度传感器不可读"
        # 主板组的实时风扇/温度（同一张快照里顺带取的，不需要额外开销）
        self._live_fans: list = []
        self._live_board_rows: list = []
        self._pending: list[str] = []
        self._query = ""
        self._closed = False

        self._build_ui()
        self._apply_local_style()
        self._render()

    # ------------------------------------------------------------ public API

    def live_board_rows(self) -> list[tuple[str, str]]:
        """主板组的实时传感器行（风扇转速 + SuperIO 温度），给详情页用。"""
        return list(self._live_board_rows)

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

        metrics_row = ResponsiveGrid(min_item_width=theme.sp(230), max_columns=4, even_columns=True)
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
                # CPU / 内存两张卡都画实时曲线，参数收在右上角
                chart=(category in ("cpu", "memory")),
                meta_in_header=(category in ("cpu", "memory")),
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
        self._empty_card.setProperty("role", "emptyCard")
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
        if category in self._pending:
            return "…", pending_text
        return "—", "暂无数据"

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
            parts.append(f"{self._live_temp:.0f} °C")
        if self._live_fan is not None:
            parts.append(f"{self._live_fan:.0f} RPM")
        if self._live_power is not None:
            parts.append(f"{self._live_power:.0f} W")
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

        if payload.get("fans") is not None:
            self._live_fans = payload["fans"]
        if payload.get("board_rows") is not None:
            self._live_board_rows = payload["board_rows"]

        load = payload.get("load")
        if load is None:
            return
        # LHM 没温度/风扇时它的负载也可能恒为 0，此时上面算的 psutil 负载更可信
        # （payload["load"] 本来就是 psutil 的结果，这里只是确保不被覆盖）
        if payload.get("temp") is not None:
            self._live_temp = payload["temp"]
        if payload.get("fan") is not None:
            self._live_fan = payload["fan"]
        if payload.get("power") is not None:
            self._live_power = payload["power"]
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
        | 有待机温度 | ``30.5 °C · 29.2 °C`` |
        | SPD 读到了内存条，但它没有热敏电阻 | 「内存条无温度传感器」 |
        | SPD 读到了内存条，温度条目存在但读不出值（没提权/驱动） | 「内存温度需管理员权限」 |
        | 根本没采 SPD（默认配置，省 4.6 秒启动） | 留空 |
        """
        temps = self._live_mem_temps or []
        if temps:
            return " · ".join(f"{item['value']:.1f} °C" for item in temps)
        if self._live_sensor_error:
            return self._live_sensor_error
        if self._live_mem_load is None:
            return ""
        # 从未采过 SPD：不提温度（默认配置就是这样，避免误导）
        if not self._live_mem_has_dimm:
            return ""
        if not self._live_dimm_count:
            # 采到了 memory 组却没有内存条节点：不是权限问题就是 SPD 读失败
            return "内存条信息需管理员权限" if not self._live_is_admin else "未读到内存 SPD"
        if self._live_mem_temp_expected:
            # 节点里有 DIMM 温度条目，但值读不出来 → 多半是没权限/缺驱动
            return "内存温度需管理员权限" if not self._live_is_admin else "内存温度不可读（需 PawnIO 驱动）"
        return "内存条无温度传感器"

    def _on_live_memory(self, payload: dict) -> None:
        """从同一条采样里更新内存卡片。"""
        load = payload.get("memory_load")
        if load is not None:
            self._live_mem_load = float(load)
            self._mem_history.append(self._live_mem_load)
        temps = payload.get("memory_temps")
        if temps is not None:
            self._live_mem_temps = temps
        dimm_count = payload.get("dimm_count")
        if dimm_count is not None:
            self._live_dimm_count = int(dimm_count)
        sampled = payload.get("mem_spd_sampled")
        if sampled is not None:
            self._live_mem_has_dimm = bool(sampled)
        if payload.get("mem_temp_expected") is not None:
            self._live_mem_temp_expected = bool(payload["mem_temp_expected"])
        if payload.get("is_admin") is not None:
            self._live_is_admin = bool(payload["is_admin"])
        if payload.get("sensor_degraded") is not None:
            self._live_sensor_degraded = bool(payload["sensor_degraded"])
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
        card = self._metric_cards["gpu"]
        record = self._record("gpu")
        gpus = values.items(record, "gpu")
        if not gpus:
            value, subtitle = self._metric_fallback("gpu", "正在采集显卡")
            card.set_data(value, subtitle)
            return
        primary = values.pick_primary_gpu(gpus) or gpus[0]
        value = values.mb_to_gb(primary.get("显存_MB"))
        if value == values.MISSING:
            value = _count(len(gpus), "张")
        subtitle = _join(
            _text(primary, "名称", "显卡"), _text(primary, "类型")
        )
        if "gpu" in self._pending:
            subtitle = _join(subtitle, "更新中")
        card.set_data(value, subtitle)

    def _render_storage_metric(self) -> None:
        card = self._metric_cards["storage"]
        record = self._record("storage")
        disks = values.items(record, "storage")
        if not disks:
            value, subtitle = self._metric_fallback("storage", "正在采集存储")
            card.set_data(value, subtitle, 0.0, "使用率 —")
            return
        total = _sum_capacity(disks)
        used = _sum_used(disks)
        subtitle = _join(
            _count(len(disks), "块磁盘"), f"已用 {_capacity_text(used)}"
        )
        if "storage" in self._pending:
            subtitle = _join(subtitle, "更新中")
        card.set_data(
            _capacity_text(total),
            subtitle,
            values.fraction(used, total),
            f"已用 {_capacity_text(used)} / {_capacity_text(total)}",
        )

    def _render_panels(self) -> None:
        left_cards = []
        right_cards = []
        for category in _LEFT_CATEGORIES:
            card = self._build_category_card(category)
            if card is not None:
                left_cards.append(card)
        for category in _RIGHT_CATEGORIES:
            card = self._build_category_card(category)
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
                summary = f"{len(gpus)} 张 · 独显 {dedicated} / 核显 {integrated}"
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

        if category == "monitor":
            monitors = values.items(record, "monitor")
            active = sum(
                1 for monitor in monitors
                if _status_kind(monitor.get("状态")) == "ok"
            )
            summary = f"{active} / {len(monitors)} 活动"
            devices = [
                (
                    _text(monitor, "型号", f"显示器 {index}"),
                    _join(
                        _text(monitor, "分辨率"),
                        _field(monitor, "刷新率_Hz"),
                        _text(monitor, "状态"),
                    ),
                    _status_kind(monitor.get("状态")),
                )
                for index, monitor in enumerate(monitors, start=1)
            ]
            return summary, devices

        return category, []
