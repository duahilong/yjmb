"""Windows 11 / Fluent 2 style settings page."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from core.constants import ALL_CATEGORIES, CATEGORY_LABELS
from gui import prefs, theme
from gui.components import Card, InfoBar, ToggleSwitch
from gui.icons import qicon
from gui.pages.about import AboutPage


DESCRIPTIONS = {
    "os": "版本、安装与启动时间",
    "motherboard": "芯片组与 BIOS",
    "cpu": "型号、核心与指令集",
    "memory": "容量、频率与插槽",
    "gpu": "显卡、显存与驱动",
    "storage": "磁盘、分区与占用",
    "network": "网卡、IP 与速率",
    "audio": "输出设备与驱动",
    "monitor": "型号、分辨率与刷新率",
}


class SettingsPage(QWidget):
    """Full-page settings with Windows Settings style sub-navigation."""

    settings_changed = Signal()
    open_config_requested = Signal()
    export_diagnostics_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("settingsPage")

        self._category_switches: dict[str, ToggleSwitch] = {}
        self._build_ui()
        self._load_values()

    # ------------------------------------------------------------ UI

    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        navigation = QWidget()
        navigation.setObjectName("navPane")
        navigation.setMinimumWidth(theme.sp(196))
        navigation.setMaximumWidth(theme.sp(228))
        nav_layout = QVBoxLayout(navigation)
        nav_layout.setContentsMargins(0, theme.sp(18), 0, theme.sp(12))
        nav_layout.setSpacing(theme.sp(4))

        nav_title = QLabel("设置")
        nav_title.setObjectName("sectionTitle")
        nav_title.setContentsMargins(theme.sp(16), 0, theme.sp(16), theme.sp(8))
        nav_layout.addWidget(nav_title)

        self._nav_list = QListWidget()
        self._nav_list.setObjectName("navList")
        self._nav_list.setFrameShape(QListWidget.Shape.NoFrame)
        self._nav_list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        nav_layout.addWidget(self._nav_list, 1)
        root.addWidget(navigation)

        content = QWidget()
        content.setObjectName("contentLayer")
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        content_layout.setSpacing(0)

        header = QWidget()
        header_layout = QHBoxLayout(header)
        header_layout.setContentsMargins(
            theme.sp(28), theme.sp(20), theme.sp(28), theme.sp(12)
        )
        header_layout.setSpacing(theme.sp(16))

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(theme.sp(2))
        title = QLabel("设置")
        title.setObjectName("pageTitle")
        titles.addWidget(title)
        subtitle = QLabel("管理采集类别、外观与高级选项")
        subtitle.setObjectName("pageSubtitle")
        subtitle.setWordWrap(True)
        titles.addWidget(subtitle)
        header_layout.addLayout(titles, 1)

        self._save_button = self._primary_button("保存", self.save_settings)
        self._save_button.setObjectName("saveSettingsButton")
        header_layout.addWidget(self._save_button, 0, Qt.AlignmentFlag.AlignTop)
        content_layout.addWidget(header)

        self._feedback = InfoBar("", "info")
        self._feedback.hide()
        content_layout.addWidget(self._feedback)

        self._stack = QStackedWidget()
        content_layout.addWidget(self._stack, 1)
        root.addWidget(content, 1)

        self._build_general_page()
        self._build_categories_page()
        self._build_appearance_page()
        self._build_advanced_page()
        self._about_page = AboutPage()
        self._about_page.open_config_requested.connect(self.open_config_requested.emit)
        self._about_page.export_diagnostics_requested.connect(self.export_diagnostics_requested.emit)
        self._stack.addWidget(self._about_page)

        nav_items = [
            ("常规", "settings"),
            ("采集类别", "layers"),
            ("外观", "monitor"),
            ("高级", "gauge"),
            ("关于", "info"),
        ]
        for label, icon in nav_items:
            item = QListWidgetItem(label)
            item.setIcon(qicon(icon, theme.P["text2"], theme.sp(18)))
            item.setSizeHint(item.sizeHint())
            self._nav_list.addItem(item)
        self._nav_list.currentRowChanged.connect(self._stack.setCurrentIndex)
        self._nav_list.setCurrentRow(0)

    def _build_general_page(self) -> None:
        page, layout = self._scroll_page()

        window_card = self._add_group(layout, "窗口")
        self._on_top = self._add_toggle_row(
            window_card,
            "窗口置顶",
            "让 HWInfo 窗口保持在其他窗口上方。",
            False,
        )

        display_card = self._add_group(layout, "显示")
        self._show_labels = self._add_toggle_row(
            display_card,
            "显示字段标签",
            "在硬件信息中显示字段名称。",
            True,
        )
        self._show_empty = self._add_toggle_row(
            display_card,
            "显示空值字段",
            "保留采集结果中的空字段，并以“—”显示。",
            False,
        )
        layout.addStretch(1)
        self._stack.addWidget(page)

    def _build_categories_page(self) -> None:
        page, layout = self._scroll_page()
        card = self._add_group(layout, "采集类别")
        hint = QLabel("类别开关与命令行共用同一份 config.yaml。")
        hint.setObjectName("muted")
        hint.setWordWrap(True)
        card.layout().addWidget(hint)

        for category in ALL_CATEGORIES:
            switch = self._add_toggle_row(
                card,
                CATEGORY_LABELS.get(category, category),
                DESCRIPTIONS.get(category, ""),
                True,
            )
            self._category_switches[category] = switch
        # Keep the old internal name available for callers that inspected the dialog.
        self._boxes = self._category_switches
        layout.addStretch(1)
        self._stack.addWidget(page)

    def _build_appearance_page(self) -> None:
        page, layout = self._scroll_page()
        card = self._add_group(layout, "主题与密度")

        self._theme_combo = QComboBox()
        self._theme_combo.setObjectName("themeCombo")
        for key in ("light", "dark", "system"):
            self._theme_combo.addItem(theme.THEME_LABELS[key], key)
        self._add_combo_row(
            card,
            "主题",
            "“跟随系统”会使用当前 Windows 应用主题。",
            self._theme_combo,
        )

        self._density_combo = QComboBox()
        self._density_combo.setObjectName("densityCombo")
        for key in ("compact", "standard", "large"):
            self._density_combo.addItem(theme.DENSITY_LABELS[key], key)
        self._add_combo_row(
            card,
            "信息密度",
            "调整间距与控件尺寸，正文保持易读字号。",
            self._density_combo,
        )
        layout.addStretch(1)
        self._stack.addWidget(page)

    def _build_advanced_page(self) -> None:
        page, layout = self._scroll_page()

        collect_card = self._add_group(layout, "采集")
        self._cli_parallel = self._add_toggle_row(
            collect_card,
            "默认并行采集（CLI）",
            "命令行采集默认使用并行模式；GUI 仍按类别顺序采集。",
            True,
        )
        self._timeout = QSpinBox()
        self._timeout.setObjectName("timeoutSpin")
        self._timeout.setRange(3, 120)
        self._timeout.setSuffix(" 秒")
        self._timeout.setMinimumWidth(theme.sp(96))
        self._add_combo_row(
            collect_card,
            "单模块软超时",
            "并行采集等待单模块的最长秒数，超时后记录错误。",
            self._timeout,
        )

        config_card = self._add_group(layout, "配置")
        config_hint = QLabel("设置保存在用户 config.yaml 中，并与命令行共享。")
        config_hint.setObjectName("muted")
        config_hint.setWordWrap(True)
        config_card.layout().addWidget(config_hint)
        layout.addStretch(1)
        self._stack.addWidget(page)

    # ------------------------------------------------------------ helpers

    @staticmethod
    def _scroll_page() -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setObjectName("settingsScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        layout = QVBoxLayout(content)
        layout.setContentsMargins(
            theme.sp(28), theme.sp(4), theme.sp(28), theme.sp(24)
        )
        layout.setSpacing(theme.sp(12))
        scroll.setWidget(content)
        return scroll, layout

    @staticmethod
    def _primary_button(text: str, callback) -> QWidget:
        from PySide6.QtWidgets import QPushButton

        button = QPushButton(text)
        button.setObjectName("primaryButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(callback)
        return button

    @staticmethod
    def _add_group(page_layout: QVBoxLayout, title: str) -> Card:
        card = Card(title)
        page_layout.addWidget(card)
        return card

    @staticmethod
    def _row_container() -> tuple[QWidget, QHBoxLayout, QVBoxLayout]:
        row = QWidget()
        row.setMinimumHeight(theme.sp(48))
        row_layout = QHBoxLayout(row)
        row_layout.setContentsMargins(0, theme.sp(4), 0, theme.sp(4))
        row_layout.setSpacing(theme.sp(16))

        labels = QVBoxLayout()
        labels.setContentsMargins(0, 0, 0, 0)
        labels.setSpacing(theme.sp(2))
        row_layout.addLayout(labels, 1)
        return row, row_layout, labels

    @classmethod
    def _add_toggle_row(
        cls,
        card: Card,
        title: str,
        description: str,
        checked: bool,
    ) -> ToggleSwitch:
        row, row_layout, labels = cls._row_container()
        title_label = QLabel(title)
        title_label.setWordWrap(True)
        labels.addWidget(title_label)
        if description:
            description_label = QLabel(description)
            description_label.setObjectName("muted")
            description_label.setWordWrap(True)
            labels.addWidget(description_label)

        switch = ToggleSwitch()
        switch.setChecked(checked)
        switch.setAccessibleName(title)
        row_layout.addWidget(switch, 0, Qt.AlignmentFlag.AlignVCenter)
        card.layout().addWidget(row)
        return switch

    @classmethod
    def _add_combo_row(
        cls,
        card: Card,
        title: str,
        description: str,
        control: QWidget,
    ) -> None:
        row, row_layout, labels = cls._row_container()
        title_label = QLabel(title)
        title_label.setWordWrap(True)
        labels.addWidget(title_label)
        if description:
            description_label = QLabel(description)
            description_label.setObjectName("muted")
            description_label.setWordWrap(True)
            labels.addWidget(description_label)

        control.setMinimumWidth(theme.sp(156))
        control.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        row_layout.addWidget(control, 0, Qt.AlignmentFlag.AlignVCenter)
        card.layout().addWidget(row)

    # ------------------------------------------------------------ values / saving

    def _load_values(self) -> None:
        display = prefs.display_map()
        for category, switch in self._category_switches.items():
            switch.setChecked(bool(display.get(category, True)))

        gui = prefs.get_gui_prefs()
        theme_name = gui.get("theme", "light")
        if theme_name not in theme.THEME_LABELS:
            theme_name = "light"
        self._theme_combo.setCurrentIndex(self._theme_combo.findData(theme_name))

        density = gui.get("density", "standard")
        if density == "comfortable":
            density = "standard"
        if density not in theme.DENSITY_LABELS:
            density = "standard"
        self._density_combo.setCurrentIndex(self._density_combo.findData(density))

        self._on_top.setChecked(bool(gui.get("on_top", False)))
        self._show_labels.setChecked(bool(gui.get("show_labels", True)))
        self._show_empty.setChecked(bool(gui.get("show_empty", False)))
        self._cli_parallel.setChecked(bool(prefs.get_parallel()))
        self._timeout.setValue(prefs.get_timeout())

    def save_settings(self) -> bool:
        """Persist all settings, report failures, and emit only on success."""
        failures: list[str] = []

        if not prefs.set_display(
            {category: switch.isChecked() for category, switch in self._category_switches.items()}
        ):
            failures.append("类别显示开关")

        gui_values = {
            "theme": self._theme_combo.currentData(),
            "density": self._density_combo.currentData(),
            "on_top": self._on_top.isChecked(),
            "show_labels": self._show_labels.isChecked(),
            "show_empty": self._show_empty.isChecked(),
        }
        if not prefs.set_gui_prefs(gui_values):
            failures.append("外观与显示")

        if not prefs.set_parallel(self._cli_parallel.isChecked()):
            failures.append("CLI 并行采集")

        if not prefs.set_timeout(self._timeout.value()):
            failures.append("采集超时")

        if failures:
            self._feedback.set_message("保存失败：" + "、".join(failures), "err")
            self._feedback.show()
            return False

        self._feedback.set_message("设置已保存", "ok")
        self._feedback.show()
        self.settings_changed.emit()
        return True
