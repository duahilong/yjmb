"""Windows 11 style application shell: navigation pane and command bar."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtWidgets import (
    QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
    QToolButton, QVBoxLayout, QWidget,
)

from core.constants import VERSION
from gui import theme
from gui.icons import qicon

NAV_ITEMS = [
    ("overview", "总览", "overview"),
    ("os", "操作系统", "os"),
    ("motherboard", "主板", "motherboard"),
    ("cpu", "处理器", "cpu"),
    ("memory", "内存", "memory"),
    ("gpu", "显卡", "gpu"),
    ("storage", "存储", "storage"),
    ("network", "网络", "network"),
    ("audio", "音频", "audio"),
]


class NavigationPane(QWidget):
    category_selected = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("navPane")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        # 左侧导航宽度：再收窄一档（0.9.3，184 → 148）。
        # 下限来自 QSS：列表内边距 6 + 条目左右内边距 12×2 + 图标 18 + 文字，
        # 四个汉字的「操作系统」约 106px，148 仍留有余量。
        self.setFixedWidth(theme.sp(148))
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)

        self.list = QListWidget()
        self.list.setObjectName("navList")
        self.list.setFrameShape(QListWidget.Shape.NoFrame)
        self.list.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.list.currentItemChanged.connect(self._on_current_changed)
        lay.addWidget(self.list, 1)

        # 左下角版本号：导航栏最底部，muted 小字，不抢导航的注意力。
        # 「设置 / 关于」**不在这里**：原来 footer 里那两个按钮创建后从未加入布局
        # （`footer.count() == 0`，成了隐藏的无父顶层窗口），按用户要求直接移除；
        # 设置走命令栏按钮 / Ctrl+,，关于走「更多」菜单。
        # 版本号来自 core.constants.VERSION（与 EXE 版本资源同源于 pyproject.toml）。
        self.version_label = QLabel(f"v{VERSION}")
        self.version_label.setObjectName("navVersion")
        self.version_label.setAlignment(
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        )
        self.version_label.setContentsMargins(
            theme.sp(16), theme.sp(2), theme.sp(8), theme.sp(10)
        )
        self.version_label.setToolTip(f"HWInfo {VERSION}")
        lay.addWidget(self.version_label)

        self._items: dict[str, QListWidgetItem] = {}
        for key, label, icon in NAV_ITEMS:
            item = QListWidgetItem(label)
            item.setData(Qt.ItemDataRole.UserRole, key)
            item.setIcon(qicon(icon, theme.P["text2"], theme.sp(18)))
            item.setSizeHint(item.sizeHint())
            self.list.addItem(item)
            self._items[key] = item
        self.select_category("overview")

    def _on_current_changed(self, current: QListWidgetItem | None, previous: QListWidgetItem | None) -> None:
        if current is None:
            return
        key = current.data(Qt.ItemDataRole.UserRole)
        if key:
            self.category_selected.emit(str(key))

    def select_category(self, key: str) -> None:
        item = self._items.get(key)
        if item is None:
            return
        self.list.setCurrentItem(item)
        if key in ("settings", "about"):
            self.list.setCurrentRow(-1)

    def retheme(self) -> None:
        for key, item in self._items.items():
            icon = dict((k, i) for k, _, i in NAV_ITEMS)[key]
            item.setIcon(qicon(icon, theme.P["text2"], theme.sp(18)))


class CommandBar(QWidget):
    refresh_requested = Signal()
    export_requested = Signal()
    copy_requested = Signal()
    settings_requested = Signal()
    search_changed = Signal(str)

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("commandBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(theme.sp(48))
        lay = QHBoxLayout(self)
        lay.setContentsMargins(theme.sp(20), theme.sp(8), theme.sp(16), theme.sp(8))
        lay.setSpacing(theme.sp(8))

        self.search = QLineEdit()
        self.search.setObjectName("searchBox")
        self.search.setPlaceholderText("搜索硬件或字段")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(theme.sp(280))
        self.search.textChanged.connect(self.search_changed.emit)
        lay.addWidget(self.search)
        lay.addStretch(1)

        self.refresh_button = self._button("refresh", "刷新", self.refresh_requested.emit)
        self.export_button = self._button("export", "导出 JSON", self.export_requested.emit)
        self.copy_button = self._button("copy", "复制摘要", self.copy_requested.emit)
        self.settings_button = self._button("settings", "设置", self.settings_requested.emit)
        self.more_button = self._button("more", "", lambda: None)
        self.more_button.setToolTip("更多命令")
        lay.addWidget(self.refresh_button)
        lay.addWidget(self.export_button)
        lay.addWidget(self.copy_button)
        lay.addWidget(self.settings_button)
        lay.addWidget(self.more_button)

    def _button(self, icon: str, label: str, callback) -> QToolButton:
        button = QToolButton()
        button.setText(label)
        # 图标名存成属性：retheme 不能靠 button.text() 反查 —— 采集中刷新按钮的文字
        # 是「采集中…」，查不到就回落到 "more"，图标变成三个点（审查发现）。
        button.setProperty("iconKey", icon)
        button.setIcon(qicon(icon, theme.P["text"], theme.sp(18)))
        button.setIconSize(QSize(theme.sp(18), theme.sp(18)))
        button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon if label else Qt.ToolButtonStyle.ToolButtonIconOnly)
        button.setObjectName("commandButton")
        button.clicked.connect(callback)
        return button

    def set_busy(self, busy: bool) -> None:
        self.refresh_button.setEnabled(not busy)
        self.refresh_button.setText("采集中…" if busy else "刷新")

    def retheme(self) -> None:
        for button in (self.refresh_button, self.export_button, self.copy_button,
                       self.settings_button, self.more_button):
            icon = button.property("iconKey") or "more"
            button.setIcon(qicon(icon, theme.P["text"], theme.sp(18)))
