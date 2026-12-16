"""Reusable Fluent-inspired widgets for the HWInfo desktop GUI."""
from __future__ import annotations

from PySide6.QtCore import QSize, Qt
from PySide6.QtCore import QRectF
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox, QFrame, QGridLayout, QHBoxLayout, QLabel, QProgressBar,
    QSizePolicy, QVBoxLayout, QWidget,
)

from gui import theme
from gui.icons import qicon


class Card(QFrame):
    """Base surface card: 1px outline, subtle radius, no heavy shadow."""

    def __init__(self, parent: QWidget | None = None, title: str | None = None):
        # Backward-compatible convenience: Card("标题") is treated as a title.
        if isinstance(parent, str) and title is None:
            title = parent
            parent = None
        super().__init__(parent)
        self.setObjectName("card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self._layout = QVBoxLayout(self)
        self._layout.setContentsMargins(theme.sp(14), theme.sp(12), theme.sp(14), theme.sp(12))
        self._layout.setSpacing(theme.sp(6))
        if title:
            heading = QLabel(title)
            heading.setObjectName("cardTitle")
            self._layout.addWidget(heading)

    def layout(self) -> QVBoxLayout:  # noqa: N802 - Qt API compatibility
        return self._layout


class Sparkline(QWidget):
    """极简折线图：只画最近 N 个 0~100 的采样点，用于 CPU 占用曲线。

    刻意不画坐标轴、刻度与网格——卡片只有 40px 高，任务管理器那种带坐标
    的面积图放不下，会挤掉数值和温度。
    """

    def __init__(self, points: int = 60, parent: QWidget | None = None,
                 fill_height: bool = False):
        super().__init__(parent)
        self._points = max(2, int(points))
        self._values: list[float] = []
        if fill_height:
            # 交给布局分配：卡片里把「温度/风扇」挪到右上角后，曲线可以占满
            self.setMinimumHeight(theme.sp(38))  # 标题行折两行时要给曲线让位
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        else:
            self.setFixedHeight(theme.sp(40))
            self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_values(self, values) -> None:
        self._values = [max(0.0, min(100.0, float(v))) for v in values][-self._points:]
        self.update()

    def append(self, value: float) -> None:
        self._values.append(max(0.0, min(100.0, float(value))))
        if len(self._values) > self._points:
            del self._values[:-self._points]
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        width = max(1, self.width())
        height = max(1, self.height())
        accent = QColor(theme.P["accent"])

        # 底纹：100% 参考线，避免"平线"看不出量级
        faint = QColor(theme.P["line"])
        painter.setPen(QPen(faint, 1))
        painter.drawLine(0, 1, width, 1)

        if len(self._values) < 2:
            painter.end()
            return

        step = width / (self._points - 1)
        offset = (self._points - len(self._values)) * step
        path = QPainterPath()
        for index, value in enumerate(self._values):
            x = offset + index * step
            y = height - 2 - (value / 100.0) * (height - 4)
            if index == 0:
                path.moveTo(x, y)
            else:
                path.lineTo(x, y)

        # 填充：半透明面积，视觉上更像任务管理器
        fill = QPainterPath(path)
        last_x = offset + (len(self._values) - 1) * step
        fill.lineTo(last_x, height)
        fill.lineTo(offset, height)
        fill.closeSubpath()
        area = QColor(accent)
        area.setAlpha(48)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(area)
        painter.drawPath(fill)

        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.setPen(QPen(accent, 2))
        painter.drawPath(path)
        painter.end()


class DualSparkline(QWidget):
    """双序列折线图：读 / 写两条曲线共用一个自适应纵轴（0.9.4，存储卡片用）。

    - 纵轴取**两条曲线的最大值**，所以能一眼看出谁大；不画刻度（卡片太矮）。
    - 读用强调色（蓝），写用警示色（橙/黄），右上角画两个小色点 + 「读」「写」图例。
    - 单位是字节/秒，量级跨度大（0 ~ 几 GB/s），所以按 max 归一化而不是按 100%。
    """

    def __init__(self, points: int = 60, parent: QWidget | None = None,
                 labels: tuple[str, str] = ("读", "写")):
        super().__init__(parent)
        self._points = max(2, int(points))
        self._series: list[list[float]] = [[], []]
        self._labels = labels
        self.setMinimumHeight(theme.sp(38))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def set_series(self, first, second) -> None:
        self._series = [
            [max(0.0, float(v)) for v in (first or [])][-self._points:],
            [max(0.0, float(v)) for v in (second or [])][-self._points:],
        ]
        self.update()

    def colors(self) -> tuple[QColor, QColor]:
        return QColor(theme.P["accent"]), QColor(theme.P["warn"])

    def paintEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        width = max(1, self.width())
        height = max(1, self.height())
        read_color, write_color = self.colors()

        faint = QColor(theme.P["line"])
        painter.setPen(QPen(faint, 1))
        painter.drawLine(0, 1, width, 1)

        # 图例占顶部一条，曲线画在它下面，避免图例压在曲线上
        legend_h = theme.sp(14)
        top = min(legend_h, max(2, height // 3))
        plot_h = max(2, height - top - 2)

        # 两条序列按**较短的那条**对齐右端，保证同一时刻的点在同一 x 上
        count = min(len(self._series[0]), len(self._series[1]))
        peak = 0.0
        for series in self._series:
            for value in series[-count:] if count else []:
                peak = max(peak, value)

        for series, color in ((self._series[0], read_color), (self._series[1], write_color)):
            points = series[-count:] if count else []
            if len(points) < 2 or peak <= 0.0:
                continue
            step = width / (self._points - 1)
            offset = (self._points - len(points)) * step
            path = QPainterPath()
            for index, value in enumerate(points):
                x = offset + index * step
                y = top + plot_h - (value / peak) * plot_h
                if index == 0:
                    path.moveTo(x, y)
                else:
                    path.lineTo(x, y)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(color, 2))
            painter.drawPath(path)

        # 图例：顶部右侧两个色点 + 文字，muted 颜色，不抢曲线
        font = painter.font()
        font.setPointSizeF(max(7.0, font.pointSizeF() - 2))
        painter.setFont(font)
        metrics = painter.fontMetrics()
        x = width - theme.sp(4)
        y = max(theme.sp(9), top - theme.sp(2))
        for label, color in ((self._labels[1], write_color), (self._labels[0], read_color)):
            x -= metrics.horizontalAdvance(label)
            painter.setPen(QColor(theme.P["faint"]))
            painter.drawText(x, y, label)
            x -= theme.sp(10)
            painter.setPen(QPen(color, 3))
            painter.drawLine(x, y - 3, x + theme.sp(8), y - 3)
            x -= theme.sp(4)
        painter.end()


class ResponsiveGrid(QWidget):
    """按可用宽度自动决定列数的栅格容器。

    用于总览页：宽度够就一行四列（指标卡）/ 两列（左右面板），窄了自动
    折成 2×2 或单列堆叠——否则卡片会被挤到 200px 出头，数字与文字折行、
    甚至被裁掉。

    只在列数真正变化时才重排，避免每次 resize 都重建布局导致闪烁。
    """

    def __init__(self, min_item_width: int, max_columns: int = 4,
                 gap: int | None = None, even_columns: bool = False,
                 fixed_columns: int | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        self._min_item = max(120, int(min_item_width))
        self._max_columns = max(1, int(max_columns))
        self._gap = theme.sp(12) if gap is None else gap
        # 只在能整除的列数间切换：4 张卡宁可 2×2，也不要 3+1 那种残缺行
        self._even_columns = bool(even_columns)
        # 固定列数：给「永远一行 N 列」用的，宽度再窄也不折行
        # （子控件自己的最小宽度必须留够，否则会被挤出可视区）
        self._fixed_columns = max(1, int(fixed_columns)) if fixed_columns else None
        self._items: list[QWidget] = []
        self._columns = 0
        # 子控件"本来的"最小宽度：按视口收紧后要能恢复
        self._orig_min: dict[int, int] = {}

        self._grid = QGridLayout(self)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(self._gap)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)

    def set_items(self, items) -> None:
        """设置子控件（按顺序换行填充）。"""
        for item in self._items:
            item.setParent(None)
        self._items = list(items)
        self._orig_min = {id(item): max(0, item.minimumWidth()) for item in self._items}
        for item in self._items:
            # 先挂到栅格，具体位置在 _relayout 里定
            self._grid.addWidget(item, 0, 0)
        self._columns = 0
        self._relayout()
        self._cap_item_min_widths()

    def items(self) -> list[QWidget]:
        return list(self._items)

    def columns(self) -> int:
        return self._columns

    def _target_columns(self, width: int) -> int:
        if not self._items:
            return 1
        if self._fixed_columns:
            return min(self._fixed_columns, len(self._items))
        usable = max(1, width)
        fit = (usable + self._gap) // (self._min_item + self._gap)
        limit = max(1, min(self._max_columns, len(self._items), int(fit)))
        if self._even_columns:
            for candidate in range(limit, 0, -1):
                if len(self._items) % candidate == 0:
                    return candidate
        return limit

    def _relayout(self) -> None:
        columns = self._target_columns(self.width())
        if columns == self._columns:
            return
        self._columns = columns
        for index, item in enumerate(self._items):
            row, column = divmod(index, columns)
            self._grid.addWidget(item, row, column)
        # 清掉多余的行/列拉伸，保证均分
        for column in range(self._grid.columnCount()):
            self._grid.setColumnStretch(column, 1 if column < columns else 0)
        for row in range(self._grid.rowCount()):
            self._grid.setRowStretch(row, 0)

    def _cap_item_min_widths(self) -> None:
        """把子控件最小宽度压到「不超过单列可用宽」。

        「永远一行 N 列」（``fixed_columns``）时，子控件自己的最小宽（比如指标卡的
        ``sp(160)``）在大密度 + 最小窗口下会超过单列可用宽，卡片就被挤出可视区，
        而横向滚动条是关掉的（0.9.3 审查发现）。这里按视口均分收紧，窗口变宽后
        恢复原值——宁可文字折行，也不要把卡片裁掉。
        """
        if not self._items:
            return
        columns = self._columns or self._target_columns(self.width())
        if columns < 1 or self.width() <= 0:
            return
        per = max(1, (self.width() - self._gap * (columns - 1)) // columns)
        for item in self._items:
            orig = self._orig_min.get(id(item), 0)
            if orig:
                item.setMinimumWidth(min(orig, per))

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        self._relayout()
        self._cap_item_min_widths()


class MetricCard(Card):
    """Summary metric used on the overview page."""

    def __init__(self, icon: str, title: str, value: str, subtitle: str = "",
                 parent: QWidget | None = None, progress: float | None = None,
                 progress_label: str = "", chart: bool = False,
                 meta_in_header: bool = False, dual_chart: bool = False):
        super().__init__(parent)
        self._layout.setContentsMargins(theme.sp(14), theme.sp(8), theme.sp(14), theme.sp(8))
        self._layout.setSpacing(theme.sp(4))
        self.setFixedHeight(theme.sp(152))
        # 四张卡共用同一个最小宽度：栅格按 stretch 均分，最小宽度不一致就会
        # 出现"内容多的那张更宽、且压不下去"的情况。
        # 160 是「永远一行四列」的硬约束：窗口最小宽 960 时单卡只有约 182px，
        # 最小宽超过它卡片就会被挤出可视区（0.9.3）。
        self.setMinimumWidth(theme.sp(160))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

        self.value_label = QLabel(value)
        self.value_label.setObjectName("metricValue")
        self.value_label.setWordWrap(True)

        self.subtitle_label = QLabel(subtitle)
        self.subtitle_label.setObjectName("metricSubtitle")

        self._icon_label = QLabel()
        self._icon_label.setPixmap(
            qicon(icon, theme.P["accent"], theme.sp(20)).pixmap(theme.sp(20), theme.sp(20))
        )
        self._title_label = QLabel(title)
        self._title_label.setObjectName("metricLabel")

        self._top = QHBoxLayout()
        self._top.setSpacing(theme.sp(8))
        self._top.addWidget(self._icon_label)
        self._top.addWidget(self._title_label)

        # 只有图表模式才考虑把参数放标题行；普通卡片保持"标题 / 数值 / 副标题"。
        # 双曲线（存储卡）同样要把参数放右上角，所以条件里带上 dual_chart。
        self._meta_in_header = bool((chart or dual_chart) and meta_in_header)

        if self._meta_in_header:
            # 参数放标题行右侧：宽度够就单行，不够就折成两行，
            # **不省略文字**（曲线让出约 20px，仍高于最小高度）。
            self._top.addWidget(self.subtitle_label, 1)
            self.subtitle_label.setWordWrap(True)
            self.subtitle_label.setAlignment(
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter
            )
            self.subtitle_label.setSizePolicy(
                QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred
            )
            self._meta_wrapped = None  # None 表示尚未计算，首次 resize 必须真正应用一次
        else:
            self._top.addStretch(1)
        self.layout().addLayout(self._top)

        self.layout().addWidget(self.value_label)

        if not self._meta_in_header:
            self.subtitle_label.setWordWrap(True)
            self.layout().addWidget(self.subtitle_label)

        self.progress: QProgressBar | None = None
        self.progress_label = QLabel(progress_label)
        self.progress_label.setParent(self)  # 没父控件的 QLabel 一 show 就是独立顶层窗口
        self.progress_label.setObjectName("muted")
        self.progress_label.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.chart: Sparkline | None = None
        self.dual_chart: DualSparkline | None = None
        # 注意：chart / dual_chart 模式下 ``progress`` / ``progress_label`` **被显式忽略**
        # （曲线占掉高度，不画进度条）。调用方不要指望它们生效——总览的内存 / 存储卡
        # 就是曲线模式；需要进度条就别传 chart。
        if dual_chart:
            # 存储卡片：读 / 写两条曲线共用自适应纵轴
            self.dual_chart = DualSparkline()
            self.layout().addWidget(self.dual_chart, 1)
            self.progress_label.hide()
        elif chart:
            # 图表模式不再堆进度条：这块高度给曲线
            self.chart = Sparkline(fill_height=True)
            self.layout().addWidget(self.chart, 1)
            self.progress_label.hide()
        elif progress is not None:
            self.progress = QProgressBar()
            self.progress.setRange(0, 100)
            self.progress.setValue(max(0, min(100, int(round(progress * 100)))))
            self.progress.setTextVisible(False)
            self.progress.setFixedHeight(theme.sp(4))
            self.layout().addWidget(self.progress)
            self.layout().addWidget(self.progress_label)
        else:
            self.progress_label.hide()

    def set_data(self, value: str, subtitle: str = "", progress: float | None = None,
                 progress_label: str = "", history=None, history2=None) -> None:
        self.value_label.setText(value)
        literal = self.subtitle_label.text()
        self.subtitle_label.setText(subtitle)
        if self._meta_in_header and subtitle != literal:
            self._refit_meta()
        if self.progress is not None:
            if progress is None:
                # 没有数据就不画进度条：空进度条看起来像「0% 已用」
                self.progress.hide()
                self.progress_label.hide()
            else:
                self.progress.show()
                self.progress.setValue(max(0, min(100, int(round(progress * 100)))))
                if progress_label:
                    self.progress_label.setText(progress_label)
                    self.progress_label.show()
                else:
                    self.progress_label.hide()
        if self.chart is not None and history is not None:
            self.chart.set_values(history)
        if self.dual_chart is not None and history is not None:
            self.dual_chart.set_series(history, history2 or [])
        if self.progress is None:
            # 图表 / 双曲线模式没有进度条：progress_label 也不该被显示出来
            self.progress_label.hide()

    # ------------------------------------------------------------ 标题行参数

    def _header_space(self) -> int:
        """标题行里除图标/标题外还剩多少宽度给参数文字。"""
        margins = self._layout.contentsMargins()
        space = self.width() - margins.left() - margins.right()
        space -= self._icon_label.sizeHint().width() + self._top.spacing()
        space -= self._title_label.sizeHint().width()
        return max(0, space - self._top.spacing())

    def _refit_meta(self) -> None:
        """参数文字放不下时折成两行，而不是省略。

        实测卡片 182px 高：标题 24 / 数值 46 / 曲线最小 67，加上边距与间距，
        把标题行从 1 行撑到 2 行（+20px）后曲线仍有约 62px——够用，
        所以没有理由牺牲信息完整性去画省略号。
        """
        if not self._meta_in_header:
            return
        text = self.subtitle_label.text()
        needed = self.subtitle_label.fontMetrics().horizontalAdvance(text)
        space = self._header_space()
        wrapped = needed > space
        if wrapped == getattr(self, "_meta_wrapped", False):
            return
        self._meta_wrapped = wrapped
        self.subtitle_label.setWordWrap(wrapped)
        # 折行需要明确的宽度约束，否则标签会按整段文字宽度去要空间
        self.subtitle_label.setFixedWidth(space if wrapped else 16777215)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt 命名
        super().resizeEvent(event)
        self._refit_meta()


class StatusPill(QLabel):
    def __init__(self, text: str = "", kind: str = "ok", parent: QWidget | None = None):
        super().__init__(text, parent)
        self.setObjectName("statusPill")
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.set_kind(kind)

    def set_kind(self, kind: str) -> None:
        kind = kind if kind in ("ok", "warn", "err", "off") else "off"
        fg = theme.P[kind]
        bg = theme.P.get(f"{kind}_bg", theme.P["field"])
        self.setStyleSheet(
            f"color: {fg}; background-color: {bg}; border-radius: {theme.sp(4)}px;"
            f"padding: {theme.sp(2)}px {theme.sp(8)}px;"
        )


class DeviceRow(QFrame):
    """One physical/logical device inside a DeviceGroupCard."""

    def __init__(self, name: str, spec: str = "", status: str = "ok", parent: QWidget | None = None):
        super().__init__(parent)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(theme.sp(2), 0, 0, 0)
        lay.setSpacing(theme.sp(8))

        dot = QLabel()
        dot.setFixedSize(theme.sp(7), theme.sp(7))
        color = theme.P.get(status, theme.P["off"])
        dot.setStyleSheet(f"background-color: {color}; border-radius: {theme.sp(4)}px;")
        lay.addWidget(dot, 0, Qt.AlignmentFlag.AlignTop)

        name_label = QLabel(name)
        name_label.setObjectName("deviceName")
        name_label.setWordWrap(True)
        name_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(name_label, 1)

        spec_label = QLabel(spec)
        spec_label.setObjectName("deviceSpec")
        spec_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignTop)
        spec_label.setWordWrap(True)
        lay.addWidget(spec_label, 0)


class DeviceGroupCard(Card):
    """Category header with a list of individual devices."""

    def __init__(self, category: str, icon: str, summary: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self._layout.setContentsMargins(theme.sp(8), theme.sp(4), theme.sp(8), theme.sp(4))
        self._layout.setSpacing(theme.sp(2))
        header = QHBoxLayout()
        header.setSpacing(theme.sp(8))
        icon_label = QLabel()
        icon_label.setPixmap(qicon(icon, theme.P["accent"], theme.sp(17)).pixmap(theme.sp(17), theme.sp(17)))
        title = QLabel(category)
        title.setObjectName("cardTitle")
        header.addWidget(icon_label)
        header.addWidget(title)
        header.addStretch(1)
        self.summary_label = QLabel(summary)
        self.summary_label.setObjectName("muted")
        self.summary_label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        header.addWidget(self.summary_label)
        self.layout().addLayout(header)

        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {theme.P['line']};")
        self.layout().addWidget(line)

        self.devices_layout = QVBoxLayout()
        self.devices_layout.setContentsMargins(0, 0, 0, 0)
        self.devices_layout.setSpacing(0)
        self.layout().addLayout(self.devices_layout)

    def set_summary(self, summary: str) -> None:
        self.summary_label.setText(summary)

    def set_devices(self, devices: list[tuple[str, str, str]]) -> None:
        while self.devices_layout.count():
            item = self.devices_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        for name, spec, status in devices:
            self.devices_layout.addWidget(DeviceRow(name, spec, status, self))


class PropertyGroup(Card):
    """Two-column property group used by category detail pages."""

    def __init__(self, title: str, rows: list[tuple[str, str]] | None = None,
                 parent: QWidget | None = None):
        super().__init__(parent)
        heading = QLabel(title)
        heading.setObjectName("cardTitle")
        self.layout().addWidget(heading)
        line = QFrame()
        line.setFixedHeight(1)
        line.setStyleSheet(f"background-color: {theme.P['line']};")
        self.layout().addWidget(line)
        self.rows_layout = QVBoxLayout()
        self.rows_layout.setContentsMargins(0, 0, 0, 0)
        self.rows_layout.setSpacing(theme.sp(6))
        self.layout().addLayout(self.rows_layout)
        if rows:
            self.set_rows(rows)

    def set_rows(self, rows: list[tuple[str, str]]) -> None:
        self.setMinimumHeight(0)
        while self.rows_layout.count():
            item = self.rows_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.hide()
                widget.deleteLater()
        for label, value in rows:
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(theme.sp(12))
            key = QLabel(label)
            key.setObjectName("propertyLabel")
            key.setMinimumWidth(theme.sp(120))
            val = QLabel(value)
            val.setObjectName("propertyValue")
            val.setWordWrap(True)
            val.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
            lay.addWidget(key, 0, Qt.AlignmentFlag.AlignTop)
            lay.addWidget(val, 1)
            self.rows_layout.addWidget(row)
        self.layout().activate()
        self.setMinimumHeight(self.layout().sizeHint().height())


class InfoBar(QFrame):
    def __init__(self, message: str = "", kind: str = "info", parent: QWidget | None = None):
        super().__init__(parent)
        self.setObjectName("infoBar")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(theme.sp(12), theme.sp(8), theme.sp(12), theme.sp(8))
        lay.setSpacing(theme.sp(8))
        self.icon_label = QLabel()
        self.icon_label.setFixedSize(theme.sp(18), theme.sp(18))
        self.message_label = QLabel(message)
        self.message_label.setWordWrap(True)
        self.message_label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.icon_label)
        lay.addWidget(self.message_label, 1)
        self.set_message(message, kind)

    def set_message(self, message: str, kind: str = "info") -> None:
        kind = kind if kind in ("info", "ok", "warn", "err") else "info"
        color = theme.P.get(kind, theme.P["accent"])
        bg = theme.P.get(f"{kind}_bg", theme.P["accent_soft"])
        icon = "warning" if kind in ("warn", "err") else ("check" if kind == "ok" else "info")
        self.icon_label.setPixmap(qicon(icon, color, theme.sp(18)).pixmap(theme.sp(18), theme.sp(18)))
        self.message_label.setText(message)
        self.setStyleSheet(
            f"QFrame#infoBar {{ background-color: {bg}; border: 1px solid {color};"
            f"border-radius: {theme.sp(4)}px; }}"
        )


class ToggleSwitch(QCheckBox):
    """Compact Windows-style switch without text; pair it with a QLabel."""

    def __init__(self, parent: QWidget | None = None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMinimumSize(theme.sp(44), theme.sp(22))
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(theme.sp(44), theme.sp(22))

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = self.rect()
        track = QRectF(rect.left(), rect.top() + (rect.height() - theme.sp(20)) / 2,
                       theme.sp(40), theme.sp(20))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(theme.P["accent"] if self.isChecked() else theme.P["faint"]))
        painter.drawRoundedRect(track, theme.sp(10), theme.sp(10))
        diameter = theme.sp(14)
        cx = track.right() - diameter - theme.sp(3) if self.isChecked() else track.left() + theme.sp(3)
        cy = track.center().y() - diameter / 2
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(QRectF(cx, cy, diameter, diameter))
        painter.end()

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton:
            self.setChecked(not self.isChecked())
            event.accept()
            return
        super().mousePressEvent(event)
