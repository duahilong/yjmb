"""Windows 11 / Fluent 2 style about page."""
from __future__ import annotations

import platform

from PySide6.QtCore import Qt, Signal, qVersion
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from PySide6 import __version__ as pyside_version

from core.constants import VERSION
from gui import theme
from gui.components import Card, PropertyGroup
from gui.icons import app_icon


class AboutPage(QWidget):
    """Application identity, runtime details, and diagnostic actions."""

    open_config_requested = Signal()
    export_diagnostics_requested = Signal()

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("aboutPage")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        scroll = QScrollArea()
        scroll.setObjectName("aboutScroll")
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setObjectName("aboutContent")
        content.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        layout = QVBoxLayout(content)
        layout.setContentsMargins(
            theme.sp(32), theme.sp(26), theme.sp(32), theme.sp(28)
        )
        layout.setSpacing(theme.sp(14))

        header = QHBoxLayout()
        header.setContentsMargins(0, 0, 0, 0)
        header.setSpacing(theme.sp(16))

        icon_label = QLabel()
        icon_label.setFixedSize(theme.sp(64), theme.sp(64))
        icon_label.setPixmap(app_icon().pixmap(theme.sp(64), theme.sp(64)))
        icon_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        header.addWidget(icon_label, 0, Qt.AlignmentFlag.AlignTop)

        titles = QVBoxLayout()
        titles.setContentsMargins(0, 0, 0, 0)
        titles.setSpacing(theme.sp(3))
        app_name = QLabel("HWInfo")
        app_name.setObjectName("pageTitle")
        titles.addWidget(app_name)
        subtitle = QLabel("Windows 硬件检测工具")
        subtitle.setObjectName("pageSubtitle")
        titles.addWidget(subtitle)
        version = QLabel(f"版本 {VERSION}")
        version.setObjectName("muted")
        titles.addWidget(version)
        header.addLayout(titles, 1)
        layout.addLayout(header)

        runtime = (
            f"{platform.system()} {platform.release()} · {platform.machine()}"
        )
        info = PropertyGroup(
            "版本与运行环境",
            [
                ("应用名称", "HWInfo"),
                ("应用版本", str(VERSION)),
                ("运行环境", runtime),
                ("Python", platform.python_version()),
                ("Qt / PySide6", f"Qt {qVersion()} · PySide6 {pyside_version}"),
                ("采集后端", "WMI · Windows Registry · PowerShell · NVML（按硬件可用性）"),
                ("设计规范", "Windows 11 / Fluent 2：系统字体、明暗主题、自适应密度与清晰分区。"),
            ],
        )
        layout.addWidget(info)

        design_card = Card("设计说明")
        design_text = QLabel(
            "界面遵循 Windows 11 / Fluent 2 的克制、清晰与原生感："
            "使用左侧导航、卡片式分组、Fluent 控件尺寸和主题 token，"
            "长字段支持换行与选择复制。"
        )
        design_text.setWordWrap(True)
        design_text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        design_text.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        design_card.layout().addWidget(design_text)
        layout.addWidget(design_card)

        actions_card = Card("诊断与配置")
        actions_hint = QLabel(
            "打开配置文件以调整采集选项，或导出当前采集结果用于问题诊断。"
        )
        actions_hint.setObjectName("muted")
        actions_hint.setWordWrap(True)
        actions_card.layout().addWidget(actions_hint)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(theme.sp(10))
        config_button = self._secondary_button("打开配置", self.open_config_requested.emit)
        export_button = self._secondary_button(
            "导出诊断信息", self.export_diagnostics_requested.emit
        )
        actions.addWidget(config_button)
        actions.addWidget(export_button)
        actions.addStretch(1)
        actions_card.layout().addLayout(actions)

        layout.addWidget(actions_card)
        layout.addStretch(1)
        scroll.setWidget(content)
        root.addWidget(scroll)

    @staticmethod
    def _secondary_button(text: str, callback) -> QWidget:
        from PySide6.QtWidgets import QPushButton

        button = QPushButton(text)
        button.setObjectName("secondaryButton")
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.clicked.connect(callback)
        return button
