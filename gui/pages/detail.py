"""Windows 11 / Fluent 2 style category detail page."""
from __future__ import annotations

from PySide6.QtCore import QSize, QTimer, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from core.constants import CATEGORY_LABELS
from core.manager import CollectResult
from gui import prefs, theme, values
from gui.components import Card, InfoBar, MetricCard, PropertyGroup, StatusPill
from gui.icons import qicon


def _show_empty_enabled() -> bool:
    """「显示空值字段」开关（config.yaml 的 ``gui.show_empty``）。

    读失败按「不显示」处理——宁可少显示一排「—」，也不要因为配置异常把页面搞坏。
    """
    try:
        return bool(prefs.gui_prefs().get("show_empty", False))
    except Exception:  # pragma: no cover - 配置异常不应影响详情页
        return False


class CategoryDetailPage(QWidget):
    """Display one collected category with summary metrics and properties."""

    back_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("categoryDetailPage")

        self._category = ""
        self._result: CollectResult | None = None
        self._selected_index = 0

        self._build_ui()
        self.set_category("")

    # ------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        header = QWidget()
        header.setObjectName("detailHeader")
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(
            theme.sp(24), theme.sp(18), theme.sp(24), theme.sp(12)
        )
        header_layout.setSpacing(theme.sp(12))

        self._back_button = QToolButton()
        self._back_button.setObjectName("commandButton")
        self._back_button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonIconOnly)
        self._back_button.setIcon(qicon("back", theme.P["text"], theme.sp(18)))
        self._back_button.setIconSize(QSize(theme.sp(18), theme.sp(18)))
        self._back_button.setToolTip("返回总览")
        self._back_button.setCursor(Qt.CursorShape.PointingHandCursor)
        self._back_button.clicked.connect(self.back_requested.emit)
        header_layout.addWidget(self._back_button, 0, Qt.AlignmentFlag.AlignTop)

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(theme.sp(3))
        self._title = QLabel("类别详情")
        self._title.setObjectName("pageTitle")
        self._title.setWordWrap(True)
        titles.addWidget(self._title)

        self._summary = QLabel("尚未采集")
        self._summary.setObjectName("pageSubtitle")
        self._summary.setWordWrap(True)
        self._summary.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self._summary.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        titles.addWidget(self._summary)
        header_layout.addLayout(titles, 1)

        self._status = StatusPill("暂无数据", "off")
        header_layout.addWidget(self._status, 0, Qt.AlignmentFlag.AlignTop)
        root.addWidget(header)

        self._scroll = QScrollArea()
        self._scroll.setObjectName("detailScroll")
        self._scroll.setFrameShape(QFrame.Shape.NoFrame)
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        self._content = QWidget()
        self._content.setObjectName("detailContent")
        # 显式上背景（QSS 里有 #detailContent 规则），不依赖滚动区视口的调色板
        self._content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._body_layout = QVBoxLayout(self._content)
        self._body_layout.setContentsMargins(
            theme.sp(24), 0, theme.sp(24), theme.sp(24)
        )
        self._body_layout.setSpacing(theme.sp(12))
        self._scroll.setWidget(self._content)
        root.addWidget(self._scroll, 1)

    # ------------------------------------------------------------ public API

    def set_category(self, key: str, render: bool = True) -> None:
        """Select the category whose data should be displayed."""
        self._category = str(key or "")
        self._selected_index = 0
        self._title.setText(CATEGORY_LABELS.get(self._category, self._category or "类别详情"))
        if render:
            self._render()

    def set_result(self, result: CollectResult) -> None:
        """Replace the collection result and refresh the current category."""
        self._result = result
        self._render()

    def clear_result(self) -> None:
        """Clear all collected data while keeping the selected category."""
        self._result = None
        self._selected_index = 0
        self._render()

    # ------------------------------------------------------------ data / state

    def _data(self) -> dict | None:
        if self._result is None:
            return None
        data = self._result.data.get(self._category)
        return data if isinstance(data, dict) and data else None

    def _messages(self) -> tuple[list[str], list[str]]:
        errors: list[str] = []
        warnings: list[str] = []

        if self._result is not None:
            for entry in self._result.errors:
                if isinstance(entry, dict):
                    module = entry.get("模块") or entry.get("category") or entry.get("name")
                    if module and module not in (self._category, CATEGORY_LABELS.get(self._category)):
                        continue
                    message = entry.get("错误") or entry.get("message") or entry.get("error")
                    if message:
                        errors.append(values.human(message))
                elif entry:
                    errors.append(values.human(entry))
            entries = getattr(self._result, "warning_entries", None) or []
            if entries:
                # 带模块名的警告：只显示本类别的。否则打开「处理器」也会看到
                # 内存 / 磁盘的警告，整页还被判成「有警告」（审查发现）。
                allowed = (self._category, CATEGORY_LABELS.get(self._category))
                for entry in entries:
                    if not isinstance(entry, dict):
                        continue
                    module = entry.get("模块") or entry.get("category") or entry.get("name")
                    if module and module not in allowed:
                        continue
                    message = entry.get("警告") or entry.get("message") or entry.get("warning")
                    if message:
                        warnings.append(values.human(message))
            else:
                # 旧结果 / 测试里手工构造的 CollectResult 只有字符串警告，
                # 没有模块信息，无法过滤 —— 保持原样全量显示。
                for message in self._result.warnings:
                    if message:
                        warnings.append(values.human(message))

        for message in values.warnings(self._data()):
            if message:
                warnings.append(values.human(message))

        # Collectors and the manager can both surface the same warning.
        return list(dict.fromkeys(errors)), list(dict.fromkeys(warnings))

    def _refresh_header(self, data: dict | None) -> None:
        errors, warnings = self._messages()
        if errors:
            self._status.setText("采集失败")
            self._status.set_kind("err")
        elif data is None:
            self._status.setText("暂无数据")
            self._status.set_kind("off")
        elif warnings:
            self._status.setText("有警告")
            self._status.set_kind("warn")
        else:
            self._status.setText("正常")
            self._status.set_kind("ok")

        if data is None:
            self._summary.setText("尚未采集或采集失败")
        elif self._category in values.LIST_CATEGORIES:
            devices = values.items(data, self._category)
            if devices:
                index = max(0, min(self._selected_index, len(devices) - 1))
                self._summary.setText(self._device_summary(self._category, devices[index]))
            else:
                self._summary.setText("未检测到设备")
        else:
            self._summary.setText(self._scalar_summary(data))

    def _scalar_summary(self, data: dict) -> str:
        if self._category == "os":
            return values.field_value("系统名称", data.get("系统名称"))
        if self._category == "motherboard":
            return self._join_values(
                values.field_value("厂商", data.get("厂商")),
                values.field_value("型号", data.get("型号")),
            )
        if self._category == "cpu":
            return values.field_value("名称", data.get("名称"))
        if self._category == "memory":
            return self._join_values(
                values.field_value("总容量_GB", data.get("总容量_GB")),
                values.field_value("通道模式", data.get("通道模式")),
            )
        return CATEGORY_LABELS.get(self._category, self._category)

    @staticmethod
    def _join_values(*parts: str) -> str:
        useful = [part for part in parts if part and part != values.MISSING]
        return " · ".join(useful) if useful else values.MISSING

    @staticmethod
    def _device_name(category: str, device: dict, index: int) -> str:
        if category == "memory":
            return values.memory_device_name(device, index + 1)
        for key in ("名称", "型号", "插槽"):
            value = device.get(key)
            if value not in (None, ""):
                return values.field_value(key, value)
        return f"设备 {index + 1}"

    @classmethod
    def _device_summary(cls, category: str, device: dict) -> str:
        name = cls._device_name(category, device, 0)
        if category == "gpu":
            detail = values.field_value("类型", device.get("类型"))
        elif category == "storage":
            detail = values.field_value("容量_GB", device.get("容量_GB"))
        elif category == "network":
            detail = values.field_value("状态", device.get("状态"))
        elif category == "audio":
            detail = values.field_value("位置", device.get("位置"))
        else:
            detail = ""
        return cls._join_values(name, detail)

    # ------------------------------------------------------------ rendering

    @staticmethod
    def _clear_layout(layout) -> None:
        while layout.count():
            item = layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
                continue
            child = item.layout()
            if child is not None:
                CategoryDetailPage._clear_layout(child)

    def _render(self) -> None:
        self._clear_layout(self._body_layout)
        data = self._data()
        errors, warnings = self._messages()
        self._refresh_header(data)

        for message in errors:
            self._body_layout.addWidget(InfoBar(message, "err"))
        for message in warnings:
            self._body_layout.addWidget(InfoBar(message, "warn"))

        if data is None:
            if not errors:
                self._body_layout.addWidget(
                    InfoBar("尚未采集该类别的数据，请返回总览后刷新。", "info")
                )
            self._body_layout.addStretch(1)
            self._schedule_content_fit()
            return

        if self._category == "memory":
            self._render_memory(data)
        elif self._category in values.LIST_CATEGORIES:
            self._render_device_list(data)
        else:
            self._render_scalar(data)
        self._body_layout.addStretch(1)
        self._schedule_content_fit()

    def _schedule_content_fit(self) -> None:
        QTimer.singleShot(0, self._fit_content)

    def _fit_content(self) -> None:
        self._body_layout.activate()
        self._content.setMinimumHeight(self._body_layout.sizeHint().height())

    def _render_scalar(self, data: dict) -> None:
        self._add_metrics(self._scalar_metrics(data))
        # 主板：SuperIO 上的风扇转速 / 温度由总览页的采样线程推送。详情页**不停采样**
        # （离开总览就停，见 MainWindow.navigate），所以这里拿到的是「离开总览那一刻」
        # 的快照——标题如实写，不叫「实时」。
        if self._category == "motherboard":
            live_rows = self._live_rows()
            if live_rows:
                self._body_layout.addWidget(
                    PropertyGroup("最近一次传感器读数（离开总览时）", live_rows)
                )
        rows = self._property_rows(data, self._category)
        if rows:
            self._body_layout.addWidget(PropertyGroup("详细信息", rows))

    def _live_rows(self) -> list[tuple[str, str]]:
        """从总览页拿到最近的实时传感器行（没有就返回空）。"""
        page = getattr(self, "live_source", None)
        if page is None:
            return []
        try:
            return list(page.live_board_rows())
        except Exception:  # pragma: no cover - 实时页不可用时安静退化成静态视图
            return []

    def _render_memory(self, data: dict) -> None:
        self._add_metrics(self._scalar_metrics(data))
        summary_rows = self._property_rows(data, "memory", skip=("内存条",))
        if summary_rows:
            self._body_layout.addWidget(PropertyGroup("内存汇总", summary_rows))

        sticks = values.items(data, "memory")
        if not sticks:
            self._body_layout.addWidget(InfoBar("未检测到单条内存信息。", "info"))
            return

        self._selected_index = max(0, min(self._selected_index, len(sticks) - 1))
        combo = self._add_device_selector(
            [self._device_name("memory", stick, index) for index, stick in enumerate(sticks)],
            self._selected_index,
        )
        properties = PropertyGroup("内存条详情")
        self._body_layout.addWidget(properties)
        combo.currentIndexChanged.connect(
            lambda index: self._select_memory(index, sticks, properties)
        )
        self._select_memory(self._selected_index, sticks, properties)

    def _render_device_list(self, data: dict) -> None:
        category = self._category
        devices = values.items(data, category)
        if not devices:
            self._body_layout.addWidget(InfoBar("未检测到该类别的设备。", "info"))
            return

        self._selected_index = max(0, min(self._selected_index, len(devices) - 1))
        combo = self._add_device_selector(
            [self._device_name(category, device, index) for index, device in enumerate(devices)],
            self._selected_index,
        )

        metrics = []
        for icon, title in self._metric_titles(category):
            if category == "storage" and title == "使用率":
                metrics.append(
                    MetricCard(icon, title, values.MISSING, progress=0.0, progress_label=values.MISSING)
                )
            else:
                metrics.append(MetricCard(icon, title, values.MISSING))
        self._add_metric_widgets(metrics)
        properties = PropertyGroup("设备属性")
        self._body_layout.addWidget(properties)

        partition_layout: QVBoxLayout | None = None
        if category == "storage":
            partition_card = Card("分区")
            partition_layout = QVBoxLayout()
            partition_layout.setContentsMargins(0, 0, 0, 0)
            partition_layout.setSpacing(theme.sp(6))
            partition_card.layout().addLayout(partition_layout)
            self._body_layout.addWidget(partition_card)

        combo.currentIndexChanged.connect(
            lambda index: self._select_device(
                index, category, devices, metrics, properties, partition_layout
            )
        )
        self._select_device(
            self._selected_index, category, devices, metrics, properties, partition_layout
        )

    def _select_memory(self, index: int, sticks: list[dict], properties: PropertyGroup) -> None:
        if not sticks:
            return
        index = max(0, min(index, len(sticks) - 1))
        self._selected_index = index
        rows = self._property_rows(sticks[index], "memory")
        if sticks[index].get("插槽"):
            rows = [
                ("通道", values.memory_slot_label(sticks[index].get("插槽")))
                if label == "插槽" else (label, value)
                for label, value in rows
            ]
        properties.set_rows(rows)

    def _select_device(
        self,
        index: int,
        category: str,
        devices: list[dict],
        metrics: list[MetricCard],
        properties: PropertyGroup,
        partition_layout: QVBoxLayout | None,
    ) -> None:
        if not devices:
            return
        index = max(0, min(index, len(devices) - 1))
        self._selected_index = index
        device = devices[index]
        self._summary.setText(self._device_summary(category, device))
        self._update_metrics(metrics, self._device_metrics(category, device))
        properties.set_rows(self._property_rows(device, category))
        if category == "storage" and partition_layout is not None:
            self._update_partitions(partition_layout, device)

    # ------------------------------------------------------------ metrics

    def _metric_titles(self, category: str) -> list[tuple[str, str]]:
        return {
            "gpu": [("gpu", "显存"), ("activity", "当前负载"), ("monitor", "当前分辨率")],
            "storage": [("storage", "容量"), ("layers", "已使用"), ("gauge", "使用率")],
            "network": [("network", "连接速率"), ("activity", "状态"), ("wifi", "IPv4")],
            "audio": [("audio", "状态"), ("box", "位置"), ("chip", "厂商")],
        }.get(category, [("info", "设备"), ("layers", "属性"), ("activity", "状态")])

    def _scalar_metrics(self, data: dict) -> list[MetricCard]:
        if self._category == "os":
            specs = [
                ("layers", "版本", values.field_value("版本号", data.get("版本号")), ""),
                ("chip", "架构", values.field_value("系统架构", data.get("系统架构")), ""),
                ("clock", "上次启动", values.field_value("上次启动", data.get("上次启动")), ""),
            ]
            return [MetricCard(icon, title, value, subtitle) for icon, title, value, subtitle in specs]

        if self._category == "motherboard":
            specs = [
                ("box", "型号", values.field_value("型号", data.get("型号")), ""),
                ("chip", "芯片组", self._short_chipset(data.get("芯片组")), ""),
                ("layers", "BIOS 版本", values.field_value("BIOS_版本", data.get("BIOS_版本")), ""),
            ]
            return [MetricCard(icon, title, value, subtitle) for icon, title, value, subtitle in specs]

        if self._category == "cpu":
            cores = values.field_value("核心数", data.get("核心数"))
            threads = values.field_value("线程数", data.get("线程数"))
            specs = [
                ("cpu", "核心 / 线程", f"{cores} / {threads}", ""),
                ("bolt", "基础频率", values.field_value("基础频率_MHz", data.get("基础频率_MHz")), ""),
                ("activity", "当前负载", values.field_value("当前负载_百分比", data.get("当前负载_百分比")), ""),
            ]
            return [MetricCard(icon, title, value, subtitle) for icon, title, value, subtitle in specs]

        # memory and any future scalar category
        total = data.get("总容量_GB")
        used = data.get("已使用_GB")
        return [
            MetricCard("memory", "总容量", values.field_value("总容量_GB", total)),
            MetricCard(
                "layers",
                "已使用",
                values.field_value("已使用_GB", used),
                values.field_value("通道模式", data.get("通道模式")),
            ),
            MetricCard(
                "gauge",
                "使用率",
                values.field_value("使用率_百分比", data.get("使用率_百分比")),
                "已用 / 总容量",
                progress=values.fraction_or_none(used, total),
                progress_label=values.field_value("使用率_百分比", data.get("使用率_百分比")),
            ),
        ]

    @staticmethod
    def _short_chipset(value) -> str:
        """Concise chipset label for metric cards; full text stays in properties.

        厂商判定统一走 :mod:`utils.chipset`（只认已知型号，扫不到就不猜厂商），
        避免这里和采集层各写一套、把 AMD B450 显示成 Intel B450。
        """
        if value in (None, ""):
            return values.MISSING
        from utils import chipset

        text = str(value).strip()
        normalized = chipset.normalize_name(text)
        if normalized:
            text = normalized
        return text if len(text) <= 28 else text[:27].rstrip() + "…"

    def _device_metrics(self, category: str, device: dict) -> list[dict]:
        if category == "gpu":
            load_key = "当前负载_百分比" if device.get("当前负载_百分比") is not None else "负载_百分比"
            return [
                {"value": values.field_value("显存_MB", device.get("显存_MB")),
                 "subtitle": values.field_value("显存使用_MB", device.get("显存使用_MB"))},
                {"value": values.field_value(load_key, device.get(load_key)),
                 "subtitle": values.field_value("类型", device.get("类型"))},
                {"value": values.field_value("当前分辨率", device.get("当前分辨率")),
                 "subtitle": values.field_value("刷新率_Hz", device.get("刷新率_Hz"))},
            ]
        if category == "storage":
            used, partition_total = values.disk_usage(device)
            capacity = device.get("容量_GB")
            usage_total = partition_total if partition_total > 0 else capacity
            usage = values.fraction_or_none(used, usage_total)
            partitions = device.get("分区")
            has_usage = isinstance(partitions, list) and any(
                isinstance(part, dict) and part.get("已用_GB") is not None
                for part in partitions
            )
            used_value = used if has_usage else None
            usage_value = usage * 100 if (has_usage and usage is not None) else None
            return [
                {"value": values.field_value("容量_GB", capacity),
                 "subtitle": values.field_value("接口", device.get("接口"))},
                {"value": values.field_value("已用_GB", used_value),
                 "subtitle": values.field_value("类型", device.get("类型"))},
                {"value": values.field_value("使用率_百分比", usage_value),
                 "subtitle": "已用 / 总容量", "progress": usage,
                 "progress_label": values.field_value("使用率_百分比", usage_value)},
            ]
        if category == "network":
            return [
                {"value": values.field_value("速率_Gbps", device.get("速率_Gbps")),
                 "subtitle": values.field_value("类型", device.get("类型"))},
                {"value": values.field_value("状态", device.get("状态")),
                 "subtitle": values.field_value("MAC", device.get("MAC"))},
                {"value": values.field_value("IPv4", device.get("IPv4")),
                 "subtitle": values.field_value("网关", device.get("网关"))},
            ]
        if category == "audio":
            return [
                {"value": values.field_value("状态", device.get("状态")),
                 "subtitle": values.field_value("驱动版本", device.get("驱动版本"))},
                {"value": values.field_value("位置", device.get("位置")),
                 "subtitle": values.field_value("厂商", device.get("厂商"))},
                {"value": values.field_value("厂商", device.get("厂商")),
                 "subtitle": values.field_value("名称", device.get("名称"))},
            ]
        return [
            {"value": values.MISSING, "subtitle": ""},
            {"value": values.MISSING, "subtitle": ""},
            {"value": values.MISSING, "subtitle": ""},
        ]

    @staticmethod
    def _update_metrics(metrics: list[MetricCard], specs: list[dict]) -> None:
        for metric, spec in zip(metrics, specs):
            metric.set_data(
                spec.get("value", values.MISSING),
                spec.get("subtitle", ""),
                spec.get("progress"),
                spec.get("progress_label", ""),
            )

    def _add_metrics(self, metrics: list[MetricCard]) -> None:
        self._add_metric_widgets(metrics)

    def _add_metric_widgets(self, metrics: list[MetricCard]) -> None:
        if not metrics:
            return
        row = QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(theme.sp(12))
        for metric in metrics:
            row.addWidget(metric, 1)
        self._body_layout.addLayout(row)

    # ------------------------------------------------------------ selectors / tables

    def _add_device_selector(self, names: list[str], selected: int) -> QComboBox:
        card = Card("选择设备")
        combo = QComboBox()
        combo.setObjectName("deviceSelector")
        combo.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        combo.setMinimumHeight(theme.sp(32))
        combo.addItems(names)
        combo.setCurrentIndex(selected)
        combo.setToolTip(names[selected] if names else "")
        card.layout().addWidget(combo)
        self._body_layout.addWidget(card)
        return combo

    def _update_partitions(self, layout: QVBoxLayout, disk: dict) -> None:
        self._clear_layout(layout)
        partitions = disk.get("分区")
        if not isinstance(partitions, list) or not partitions:
            label = QLabel("未检测到分区信息")
            label.setObjectName("muted")
            layout.addWidget(label)
            return

        rows = [part for part in partitions if isinstance(part, dict)]
        if not rows:
            label = QLabel("未检测到分区信息")
            label.setObjectName("muted")
            layout.addWidget(label)
            return

        table = QTableWidget(len(rows), 6)
        table.setObjectName("partitionTable")
        table.setHorizontalHeaderLabels(["盘符", "标签", "文件系统", "已用", "总计", "使用率"])
        table.setFrameShape(QFrame.Shape.NoFrame)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.verticalHeader().setVisible(False)
        table.setMinimumHeight(theme.sp(180))
        table.setStyleSheet(
            f"QTableWidget {{ background: {theme.P['card']}; color: {theme.P['text']};"
            f" border: none; gridline-color: {theme.P['line']}; }}"
            f"QTableWidget::item {{ padding: {theme.sp(5)}px; }}"
            f"QHeaderView::section {{ background: {theme.P['card_alt']};"
            f" color: {theme.P['text2']}; border: none;"
            f" border-bottom: 1px solid {theme.P['line']}; padding: {theme.sp(6)}px; }}"
        )
        table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)

        for row_index, part in enumerate(rows):
            used = part.get("已用_GB")
            total = part.get("总计_GB")
            usage = values.fraction(used, total) * 100 if used is not None and total else None
            cells = [
                values.field_value("盘符", part.get("盘符")),
                values.field_value("标签", part.get("标签")),
                values.field_value("文件系统", part.get("文件系统")),
                values.field_value("已用_GB", used),
                values.field_value("总计_GB", total),
                values.field_value("使用率_百分比", usage),
            ]
            for column, text in enumerate(cells):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignVCenter)
                table.setItem(row_index, column, item)
        table.resizeRowsToContents()
        layout.addWidget(table)

    # ------------------------------------------------------------ properties

    @staticmethod
    def _property_rows(data: dict, category: str, skip: tuple[str, ...] = ()) -> list[tuple[str, str]]:
        """标量字段 → (显示名, 显示值)。

        「显示空值字段」开关（config.yaml 的 ``gui.show_empty``）为真时保留
        ``None`` / 空串 / 空列表（值显示为「—」），否则略过——避免一排「—」。
        开关在渲染时读取，改完设置重新采集/切页即生效。
        """
        hide_missing = not _show_empty_enabled()
        list_field = values.list_field(category)
        known_list_fields = set(values.LIST_FIELD.values())
        rows: list[tuple[str, str]] = []
        for key, value in data.items():
            if key.startswith("_") or key in skip or key == "分区":
                continue
            if isinstance(value, dict):
                continue
            if key == list_field or key in known_list_fields:
                continue
            if hide_missing and (value is None or value == "" or value == []):
                continue
            rows.append((values.field_label(key), values.field_value(key, value)))
        return rows
