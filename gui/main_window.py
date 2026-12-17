"""HWInfo main window: Windows 11 navigation + command bar + page stack."""
from __future__ import annotations

import ctypes
import json
import os
import socket
import sys
from datetime import datetime

from PySide6.QtCore import QUrl, Qt
from PySide6.QtGui import QColor, QDesktopServices, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QApplication, QFileDialog, QHBoxLayout, QMainWindow,
    QMenu, QMessageBox, QStackedWidget, QVBoxLayout, QWidget,
)

from core.constants import ALL_CATEGORIES, CATEGORY_LABELS
from core.manager import CollectResult
from gui import prefs, theme
from utils.logger import get_logger

logger = get_logger(__name__)
from gui.icons import app_icon
from gui.pages.about import AboutPage
from gui.pages.detail import CategoryDetailPage
from gui.pages.overview import OverviewPage
from gui.pages.settings import SettingsPage
from gui.shell import CommandBar, NavigationPane
from gui.worker import CollectWorker


class MainWindow(QMainWindow):
    def __init__(self, auto_collect: bool = True):
        super().__init__()
        self.setWindowTitle("HWInfo")
        self.setMinimumSize(960, 640)
        self.setWindowIcon(app_icon())

        self._worker: CollectWorker | None = None
        self._result: CollectResult | None = None
        self._current_category = "overview"
        self._close_after_worker = False
        self._live_connected = False
        self._closing = False
        # 传感器**不再等采集结束**：启动时实时采样立刻开 LHM（1~2 秒就有读数），
        # 首轮静态采集用 lhm_sensors=False（只读 SMBIOS，不碰驱动句柄），
        # 这样两个 Computer 可以共存。手动「刷新」才走"停实时 + 带传感器采集"。
        self._defer_sensors = False
        self._first_collect = bool(auto_collect)

        # Load theme state before constructing pages so icons and inline-colored
        # widgets are created with the correct palette from the start.
        from utils import startup_trace

        self._load_theme_state()
        startup_trace.mark("WINDOW", "主题状态载入")
        self._build_ui()
        startup_trace.mark("WINDOW", "外壳+页面构建完成")
        self._install_shortcuts()
        self.apply_appearance(rebuild=False, force=True)
        startup_trace.mark("WINDOW", "appearance 应用完成")
        self._apply_default_geometry()
        startup_trace.mark("WINDOW", "窗口几何完成")
        # 采样线程的异步重启：stop 不再阻塞 GUI，等它真正结束后由 pump 拉起来
        from PySide6.QtCore import QTimer

        self._live_pump = QTimer(self)
        self._live_pump.setInterval(300)
        self._live_pump.timeout.connect(self._pump_live)
        self._live_pump.start()

        self._status_hide = QTimer(self)
        self._status_hide.setSingleShot(True)
        self._status_hide.timeout.connect(self.statusBar().hide)

        # 搜索防抖：连续输入只在停下来 150ms 后过滤一次
        self._pending_search = ""
        self._search_timer = QTimer(self)
        self._search_timer.setSingleShot(True)
        self._search_timer.setInterval(150)
        self._search_timer.timeout.connect(
            lambda: self._apply_search(self._pending_search))

        # 先把实时采样拉起来（含 LHM 传感器），再排静态采集
        self._sync_live_cpu(self._current_category == "overview")
        if auto_collect:
            from PySide6.QtCore import QTimer
            QTimer.singleShot(60, self.start_collect)

    # ------------------------------------------------------------ UI shell

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("root")
        root.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setCentralWidget(root)
        self.statusBar().hide()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        from utils import startup_trace

        self.navigation = NavigationPane()
        self.navigation.category_selected.connect(self.navigate)
        outer.addWidget(self.navigation)
        startup_trace.mark("WINDOW", "导航栏构建完成")

        right = QWidget()
        right.setObjectName("contentLayer")
        right.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        right_lay.setSpacing(0)

        self.command_bar = CommandBar()
        self.command_bar.refresh_requested.connect(self.start_collect)
        self.command_bar.export_requested.connect(self.export_json)
        self.command_bar.copy_requested.connect(self.copy_summary)
        self.command_bar.settings_requested.connect(lambda: self.navigate("settings"))
        self.command_bar.search_changed.connect(self._on_search)
        right_lay.addWidget(self.command_bar)

        self.stack = QStackedWidget()
        right_lay.addWidget(self.stack, 1)
        outer.addWidget(right, 1)

        startup_trace.mark("WINDOW", "命令栏构建完成")
        self._pages: dict[str, QWidget] = {}
        self._build_pages()
        startup_trace.mark("WINDOW", "页面构建完成")
        self.navigate("overview")

    def _build_pages(self) -> None:
        # 旧页面马上要被 deleteLater：先把实时信号从它身上摘掉，
        # 否则采样线程会继续往一个已删除的 C++ 对象上发信号。
        old_overview = getattr(self, "overview", None)
        if old_overview is not None:
            self._disconnect_live(old_overview)

        # Clear old pages when theme/density changes require a rebuild.
        while self.stack.count():
            widget = self.stack.widget(0)
            self.stack.removeWidget(widget)
            widget.hide()
            widget.deleteLater()

        from utils import startup_trace

        startup_trace.mark("WINDOW", "开始建总览页")
        self.overview = OverviewPage()
        startup_trace.mark("WINDOW", "总览页完成")
        self.overview.category_selected.connect(self.navigate)
        self.detail = CategoryDetailPage()
        startup_trace.mark("WINDOW", "详情页完成")
        # 主板详情页需要实时风扇/温度行：直接复用总览页已经算好的结果，
        # 避免为了详情页再开一次 LHM 刷新（那会多 60~90ms）。
        self.detail.live_source = self.overview
        self.detail.back_requested.connect(lambda: self.navigate("overview"))

        # 设置页 / 关于页**懒加载**：实测 SettingsPage 构造 268ms、
        # AboutPage 26ms，而首屏根本用不到它们。延后到第一次点进去再建，
        # 直接把启动时窗口构造时间从 ~700ms 压到 ~420ms。
        built_before = getattr(self, "_lazy_built", set())
        self._lazy_built = set()
        self.settings_page = None
        self.about_page = None
        self._pages = {
            "overview": self.overview,
            "detail": self.detail,
        }
        self.stack.addWidget(self.overview)
        self.stack.addWidget(self.detail)
        for key in ("settings", "about"):
            if key in built_before:  # 主题切换后重建：原来建过的才重建
                self._ensure_page(key)

        if self._result is not None:
            self.overview.set_result(self._result)
            self.detail.set_result(self._result)
        # 采集线程还在跑时，它连的是**旧页**的绑定方法（started_categories /
        # category_done）。重建后必须改连新页，否则逐类填充会静默丢给已删除的对象，
        # 新页一直停在「正在采集…」（审查发现）。
        worker = getattr(self, "_worker", None)
        if worker is not None:
            for signal, slot in ((worker.started_categories, "set_pending"),
                                 (worker.category_done, "update_category")):
                try:
                    signal.disconnect()
                except (RuntimeError, TypeError):
                    pass
                signal.connect(getattr(self.overview, slot))
        # 搜索词也要带到新页：搜索框里还写着关键词、新页却不过滤，会像"数据变了"。
        query = self.command_bar.search.text() if hasattr(self, "command_bar") else ""
        if query.strip():
            self.overview.set_search(query)
        # 页面是新建的：实时信号必须重连到新页面，并把旧页的读数/曲线接过来，
        # 否则保存一次设置后四张实时卡就永久停在占位（0.9.3 审查发现的缺陷）。
        self._live_connected = False
        self._connect_live()
        if old_overview is not None:
            self.overview.adopt_live_state(old_overview)
        self.navigate(self._current_category, force=True)

    # ------------------------------------------------------------ appearance

    def _load_theme_state(self) -> None:
        saved = prefs.gui_prefs()
        theme_name = saved.get("theme", "light")
        if theme_name == "system":
            theme_name = self._system_theme()
        theme.set_theme(theme_name)
        theme.set_density(saved.get("density", "standard"))

    def _apply_palette(self) -> None:
        app = QApplication.instance()
        if app is None:
            return
        palette = app.palette()
        mapping = {
            QPalette.ColorRole.Window: theme.P["layer"],
            QPalette.ColorRole.WindowText: theme.P["text"],
            QPalette.ColorRole.Base: theme.P["card"],
            QPalette.ColorRole.AlternateBase: theme.P["card_alt"],
            QPalette.ColorRole.Text: theme.P["text"],
            QPalette.ColorRole.Button: theme.P["card"],
            QPalette.ColorRole.ButtonText: theme.P["text"],
            QPalette.ColorRole.Highlight: theme.P["accent"],
            QPalette.ColorRole.HighlightedText: theme.P["on_accent"],
            QPalette.ColorRole.ToolTipBase: theme.P["card"],
            QPalette.ColorRole.ToolTipText: theme.P["text"],
        }
        for role, color in mapping.items():
            palette.setColor(role, QColor(color))
        app.setPalette(palette)

    def _apply_window_theme(self) -> None:
        if sys.platform != "win32":
            return
        try:
            hwnd = int(self.winId())
            dark = int(theme.get_theme() == "dark")
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                hwnd, 20, ctypes.byref(ctypes.c_int(dark)), ctypes.sizeof(ctypes.c_int)
            )
        except Exception:
            pass

    def _appearance_key(self) -> tuple[str, str]:
        """当前外观两要素（主题 / 密度），用来判断"外观有没有真的变"。"""
        return (theme.get_theme(), theme.get_density())

    def apply_appearance(self, rebuild: bool = True, force: bool = False) -> None:
        """应用外观。

        两处**重复劳动**已去掉（0.9.3 性能审查 Top 2）：
        - QSS 字符串与当前一致就不再 ``setStyleSheet`` —— 相同字符串重设一次
          实测要 29ms（真实事件循环里 120ms），因为 Qt 要把整棵窗口树重新 polish；
        - 主题/密度/缩放都没变就**不重建页面** —— 保存设置时最常见的场景
          （只改了超时、并行度之类）不该让页面重建、曲线清零。

        ``force=True`` 用于**启动**：窗口建好之后必须真正再设一次样式表。
        否则样式表只在窗口存在之前应用过，Fusion 下滚动区视口拿不到重新 polish，
        详情 / 设置 / 关于页的背景会变成黑色（实测复现，0.9.3 之后审查发现）。
        """
        before = self._appearance_key()
        self._load_theme_state()
        changed = self._appearance_key() != before

        self._apply_palette()
        app = QApplication.instance()
        if app is not None:
            qss = theme.build_qss()
            if force or app.styleSheet() != qss:
                app.setStyleSheet(qss)
        self.navigation.retheme()
        self.command_bar.retheme()
        self._apply_window_theme()
        if rebuild and changed:
            self._build_pages()

    @staticmethod
    def _system_theme() -> str:
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
                return "dark" if winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0 else "light"
        except Exception:
            return "light"

    def _ensure_page(self, key: str):
        """按需创建设置页 / 关于页（幂等）。"""
        existing = self._pages.get(key)
        if existing is not None:
            return existing
        if key == "settings":
            page = SettingsPage()
            page.settings_changed.connect(self._on_settings_changed)
            self.settings_page = page
        elif key == "about":
            page = AboutPage()
            page.open_config_requested.connect(self.open_config)
            page.export_diagnostics_requested.connect(self.export_json)
            self.about_page = page
        else:  # pragma: no cover - 目前只有上面两种懒加载页
            raise KeyError(key)
        self._pages[key] = page
        self._lazy_built.add(key)
        self.stack.addWidget(page)
        return page

    def _on_settings_changed(self) -> None:
        self.apply_appearance(rebuild=True)
        if self._worker is not None and self._worker.isRunning():
            # 采集线程在跑时 start_collect 会早退；别让用户以为"已保存"就生效了。
            self._flash_status("设置已保存，将在当前采集结束后生效")
            return
        # 设置页自己的「设置已保存」提示在页面重建时会被吞掉（重建会新建设置页），
        # 所以主窗口状态栏也要给一次反馈。
        self._flash_status("设置已保存")
        self.start_collect()

    # ------------------------------------------------------------ navigation

    def navigate(self, category: str, force: bool = False) -> None:
        if not force and category == self._current_category and self.stack.currentWidget() is self._pages.get(category):
            return
        self._current_category = category
        # 实时 CPU 采样只在总览页运行：LHM 每次刷新约 375ms，
        # 离开总览就该停，别让后台白烧 CPU。
        self._sync_live_cpu(category == "overview")
        if category == "overview":
            self.stack.setCurrentWidget(self.overview)
        elif category in ("settings", "about"):
            self.stack.setCurrentWidget(self._ensure_page(category))
        else:
            if self._result is None:
                self.detail.set_category(category)
            else:
                self.detail.set_category(category, render=False)
                self.detail.set_result(self._result)
            self.stack.setCurrentWidget(self.detail)
        if category in ("settings", "about"):
            self.navigation.list.setCurrentRow(-1)
        else:
            self.navigation.select_category(category)

    def _on_search(self, text: str) -> None:
        """搜索框输入：**防抖 150ms**（每次按键原本都要全量重建面板）。

        清空（点 × 或按 Esc）**立即生效**，不防抖 —— 否则用户会以为过滤没解除。
        """
        self._pending_search = text
        if not text.strip():
            self._search_timer.stop()
            self._apply_search(text)
            return
        self._search_timer.start()

    def _apply_search(self, text: str) -> None:
        if text.strip():
            if self.stack.currentWidget() is not self.overview:
                self.navigate("overview")
            self.overview.set_search(text)
        else:
            # 清空搜索框必须解除过滤，否则总览还停在「未找到匹配内容」，
            # 看起来像数据丢了。
            self.overview.set_search("")

    # ------------------------------------------------------------ collection

    def start_collect(self) -> None:
        if self._worker is not None and self._worker.isRunning():
            self._flash_status("正在采集中，请稍候")
            return

        from utils import startup_trace

        startup_trace.mark("COLLECT", "start_collect 进入")
        # 首轮采集：不让批次开传感器，实时采样可以全程并行跑（传感器读数早出）
        lhm_sensors = None
        if self._first_collect:
            lhm_sensors = False
        else:
            # 手动刷新：采集批次要开传感器，不能和实时采样同时持有 PawnIO 句柄
            self._defer_sensors = True
            self._sync_live_cpu(False, keep_psutil=True)
        enabled = prefs.enabled_categories()
        self.command_bar.set_busy(True)
        self.overview.set_pending(enabled)

        if not enabled:
            self._result = CollectResult()
            self.overview.clear_result()
            self.detail.clear_result()
            self.command_bar.set_busy(False)
            # 没有可采集的类别 → 不会启动采集线程，闸门要自己放开
            self._defer_sensors = False
            self._sync_live_cpu(self._current_category == "overview")
            return

        self._worker = CollectWorker(enabled, timeout=prefs.get_timeout(), parent=self,
                                     lhm_sensors=lhm_sensors)
        self._worker.started_categories.connect(self.overview.set_pending)
        self._worker.category_done.connect(self.overview.update_category)
        self._worker.collect_finished.connect(self._on_collect_finished)
        self._worker.error.connect(self._on_collect_error)
        self._worker.finished.connect(self._on_worker_finished)
        startup_trace.mark("COLLECT", f"启动采集线程，类别={enabled}")
        self._worker.start()

    def _on_collect_finished(self, result: CollectResult) -> None:
        from utils import startup_trace

        startup_trace.mark(
            "COLLECT",
            f"采集完成 耗时={result.elapsed_seconds}s 错误={len(result.errors)} "
            f"耗时明细={dict(sorted(result.timings.items(), key=lambda x: -x[1])[:3])}",
        )
        self._result = result

        self.overview.set_result(result)
        self.detail.set_result(result)
        self.command_bar.set_busy(False)

    def _on_collect_error(self, message: str) -> None:
        self.command_bar.set_busy(False)
        self.overview.show_error(message)

    def _on_worker_finished(self) -> None:
        self.command_bar.set_busy(False)
        self._finish_worker()
        # 采集结束：放开传感器闸门，恢复总览页的实时采样
        self._defer_sensors = False
        self._first_collect = False
        self._sync_live_cpu(self._current_category == "overview")
        # 兜底：上一轮采样线程若还没真正收尾，start() 会被 Qt 静默忽略，
        # 卡片就一直是「暂无数据」。1.2 秒后再确认一次。
        from PySide6.QtCore import QTimer

        QTimer.singleShot(1200, self._ensure_live_running)
        if self._close_after_worker:
            self._close_after_worker = False
            self.close()

    def _ensure_live_running(self) -> None:
        """总览页该有实时采样却没有时补启动一次（幂等）。"""
        from gui import live_cpu

        if self._closing or self._defer_sensors or self._current_category != "overview":
            return
        if self._worker is not None and self._worker.isRunning():
            return  # 采集还在跑
        if not live_cpu.is_running():
            logger.warning("实时采样线程未在运行，补启动一次")
            self._sync_live_cpu(True)

    def _connect_live(self) -> None:
        """把采样线程的信号连到**当前**总览页（页面重建后必须重连）。"""
        if self._live_connected:
            return
        from gui import live_cpu

        instance = live_cpu.worker()
        instance.sample.connect(self.overview._on_live_cpu)
        instance.sensor_error.connect(self.overview._on_live_cpu_error)
        self._live_connected = True

    def _disconnect_live(self, page) -> None:
        """把信号从即将被删除的页面上摘掉（重复断开不算错）。"""
        import warnings

        from gui import live_cpu

        instance = live_cpu.worker()
        for signal, slot in ((instance.sample, page._on_live_cpu),
                             (instance.sensor_error, page._on_live_cpu_error)):
            try:
                # 没连过时 PySide 只发 RuntimeWarning（不抛异常），屏蔽掉别刷日志
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", RuntimeWarning)
                    signal.disconnect(slot)
            except (RuntimeError, TypeError):
                pass

    def _pump_live(self) -> None:
        """定时把「想运行但还在收尾」的采样线程拉起来（不阻塞 GUI）。"""
        if self._closing:
            return
        from gui import live_cpu

        live_cpu.pump()

    def _flash_status(self, text: str, msec: int = 3000) -> None:
        """状态栏平时隐藏（不占布局）；有反馈时临时显示，几秒后自动收起。"""
        bar = self.statusBar()
        bar.show()
        bar.showMessage(text, msec)
        if getattr(self, "_status_hide", None) is not None:
            self._status_hide.start(msec + 500)

    def _sync_live_cpu(self, should_run: bool, keep_psutil: bool = False) -> None:
        """按需启停实时 CPU 采样线程（幂等）。

        ``keep_psutil=True`` 表示「只关传感器闸门，线程继续跑 psutil」——
        采集批次期间用它，这样占用率曲线不用等整轮采集。
        """
        from gui import live_cpu

        if self._closing:
            return  # 关窗中：不要再把采样线程拉起来
        if should_run:
            self._connect_live()
            live_cpu.set_sensors_allowed(not self._defer_sensors)
            live_cpu.start_live_cpu()
        elif keep_psutil and not live_cpu.has_open_session():
            live_cpu.set_sensors_allowed(False)
            live_cpu.start_live_cpu()
        else:
            live_cpu.set_sensors_allowed(False)
            live_cpu.stop_live_cpu()

    def _finish_worker(self) -> None:
        worker = self._worker
        if worker is None:
            return
        if not worker.isRunning():
            self._worker = None
            worker.deleteLater()

    # ------------------------------------------------------------ export / tools

    def export_json(self) -> None:
        if self._result is None:
            QMessageBox.information(self, "HWInfo", "暂无可导出的数据")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "导出采集结果", f"hwinfo-{datetime.now():%Y%m%d-%H%M}.json",
            "JSON 文件 (*.json);;所有文件 (*.*)",
        )
        if not path:
            return
        payload = {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "elapsed_seconds": self._result.elapsed_seconds,
            "data": self._result.data,
            "errors": self._result.errors,
            "warnings": self._result.warnings,
            "timings": self._result.timings,
            # 读不到温度类传感器时，先看这里的驱动状态（PawnIO 是否安装/运行）
            "sensor_diagnostics": self._sensor_diagnostics(),
        }
        try:
            with open(path, "w", encoding="utf-8") as file:
                json.dump(payload, file, ensure_ascii=False, indent=2, default=str)
        except OSError as exc:
            QMessageBox.critical(self, "导出失败", str(exc))
            return
        self._flash_status(f"已导出 {os.path.basename(path)}", 4000)

    @staticmethod
    def _sensor_diagnostics() -> dict:
        """驱动/运行时诊断，导出 JSON 时附带，便于远程排查。"""
        try:
            from utils.lhm import driver_status

            return driver_status.diagnostics()
        except Exception:  # pragma: no cover
            return {}

    def copy_summary(self) -> None:
        if self._result is None:
            QMessageBox.information(self, "HWInfo", "暂无可复制的数据")
            return
        lines = [f"HWInfo · {socket.gethostname()}"]
        for category in ALL_CATEGORIES:
            data = self._result.data.get(category)
            if not isinstance(data, dict):
                continue
            lines.append(f"{CATEGORY_LABELS.get(category, category)}: {self._category_summary(category, data)}")
        lines.append(f"采集耗时 {self._result.elapsed_seconds:.2f}s · 错误 {len(self._result.errors)} · 警告 {len(self._result.warnings)}")
        QApplication.clipboard().setText("\n".join(lines))
        self._flash_status("摘要已复制", 2500)

    @staticmethod
    def _category_summary(category: str, data: dict) -> str:
        from gui.values import field_value, items
        if category == "os":
            return str(data.get("系统名称") or "—")
        if category == "cpu":
            return f"{data.get('名称', '—')} · {data.get('核心数', '—')}C/{data.get('线程数', '—')}T"
        if category == "motherboard":
            return f"{data.get('厂商', '')} {data.get('型号', '—')}".strip()
        if category == "memory":
            return f"{field_value('总容量_GB', data.get('总容量_GB'))} · {data.get('通道模式', '—')}"
        devices = items(data, category)
        if devices:
            names = []
            for device in devices[:3]:
                names.append(str(device.get("名称") or device.get("型号") or device.get("插槽") or "设备"))
            return " / ".join(names) + (" …" if len(devices) > 3 else "")
        return "—"

    def open_config(self) -> None:
        path = prefs.get_user_config_path()
        if not os.path.exists(path):
            # 全新安装（EXE 同目录没有 config.yaml）时先落一份默认配置，
            # 否则系统会报"找不到文件"，用户以为按钮坏了。
            if not self._write_default_config(path):
                self._flash_status("配置文件不存在，且无法生成默认配置")
                return
            self._flash_status("已生成默认配置文件")
        QDesktopServices.openUrl(QUrl.fromLocalFile(path))

    def _write_default_config(self, path: str) -> bool:
        """把打包内置的 config/default.yaml 复制到用户配置路径。"""
        from config.settings import get_default_config_path

        try:
            with open(get_default_config_path(), "r", encoding="utf-8") as src:
                text = src.read()
            folder = os.path.dirname(path)
            if folder:
                os.makedirs(folder, exist_ok=True)
            with open(path, "w", encoding="utf-8") as dst:
                dst.write(text)
            return True
        except Exception:
            logger.exception("生成默认配置失败: %s", path)
            return False

    def _show_more_menu(self) -> None:
        menu = QMenu(self)
        menu.addAction("重新采集已启用类别", self.start_collect)
        menu.addAction("打开配置文件", self.open_config)
        menu.addAction("复制诊断信息", self.copy_summary)
        menu.addSeparator()
        menu.addAction("关于 HWInfo", lambda: self.navigate("about"))
        menu.exec(self.command_bar.more_button.mapToGlobal(self.command_bar.more_button.rect().bottomLeft()))

    # ------------------------------------------------------------ shortcuts / lifecycle

    def _install_shortcuts(self) -> None:
        QShortcut(QKeySequence("F5"), self, activated=self.start_collect)
        QShortcut(QKeySequence("Ctrl+R"), self, activated=self.start_collect)
        QShortcut(QKeySequence("Ctrl+E"), self, activated=self.export_json)
        QShortcut(QKeySequence("Ctrl+F"), self, activated=self._focus_search)
        QShortcut(QKeySequence("Ctrl+,"), self, activated=lambda: self.navigate("settings"))
        QShortcut(QKeySequence("Alt+Left"), self, activated=lambda: self.navigate("overview"))
        QShortcut(QKeySequence("Escape"), self, activated=self._on_escape)
        QShortcut(QKeySequence("Ctrl+Shift+C"), self, activated=self.copy_summary)
        self.command_bar.more_button.clicked.connect(self._show_more_menu)

    def _on_escape(self) -> None:
        if self.command_bar.search.text():
            # 先清搜索：否则在详情页按 Esc 回到总览时，总览还过滤着旧关键词，
            # 看起来像「未找到匹配内容」（数据丢了）。
            self.command_bar.search.clear()
        elif self.stack.currentWidget() is self.detail:
            self.navigate("overview")

    def _focus_search(self) -> None:
        """Ctrl+F：聚焦并全选，直接输入就能替换旧关键词。"""
        self.command_bar.search.setFocus()
        self.command_bar.search.selectAll()

    def _apply_default_geometry(self) -> None:
        screen = QApplication.primaryScreen()
        available = screen.availableGeometry() if screen else None
        # 默认打开宽度：1440 → 1080（缩小四分之一，0.9.3）。
        # 高度不动；宽度仍受可用工作区约束，窄屏不会超出屏幕。
        preferred_w, preferred_h = 1080, 900
        if available is None:
            self.resize(preferred_w, preferred_h)
            return
        width = min(preferred_w, max(960, available.width() - 80))
        height = min(preferred_h, max(640, available.height() - 60))
        self.resize(width, height)
        self.move(available.x() + (available.width() - width) // 2,
                  available.y() + (available.height() - height) // 2)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._apply_window_theme()

    def closeEvent(self, event) -> None:  # noqa: N802
        # 先停实时采样，释放它持有的 LHM 会话
        from gui import live_cpu

        # 关窗后不能再让延时回调（_ensure_live_running / _pump_live）把线程拉起来
        self._closing = True
        if getattr(self, "_live_pump", None) is not None:
            self._live_pump.stop()
        live_cpu.set_sensors_allowed(False)
        # 只有退出时才阻塞等线程收尾（否则进程退出时线程还在跑会崩）；
        # 切页/刷新走非阻塞路径。
        if not live_cpu.stop_live_cpu(wait_ms=3000):
            # 线程可能卡在补开 memory 组（实测约 4.6s）或驱动安装（最长 180s）：
            # 以前等 3s 等不到就硬退，会带着运行中的 QThread 退出（第三轮审查）。
            self._close_attempts = getattr(self, "_close_attempts", 0) + 1
            if self._close_attempts <= 20:      # 最多再等约 10 秒
                event.ignore()
                self._flash_status("正在等待实时采样收尾，随后自动关闭…", 10000)
                from PySide6.QtCore import QTimer

                QTimer.singleShot(500, self.close)
                return
            logger.warning("实时采样线程迟迟不收尾，放弃等待直接关闭")

        worker = self._worker
        if worker is not None and worker.isRunning():
            worker.requestInterruption()
            if not worker.wait(1500):
                event.ignore()
                self._close_after_worker = True
                self._flash_status("正在等待当前采集结束，随后自动关闭…", 10000)
                return
        self._finish_worker()
        super().closeEvent(event)
