"""tests/test_startup_fixes.py - 0.9.3 审查后的修复与回归护栏

覆盖（都是审查里确认的缺陷 / 缺口）：

1. 保存设置重建页面后，实时信号必须重连到新页面，并接管旧页的读数与曲线；
2. 搜索框清空（点 × / Esc）必须解除总览过滤；
3. 采样线程的 stop 不再阻塞 GUI；「想运行但还在收尾」由 pump 拉起；
4. 首轮静态采集必须用 ``lhm_sensors=False``（否则会和实时会话抢驱动句柄）；
5. 补开 memory/storage 组失败时逐级降级，不能把会话留成 ``None``；
6. 「显示器」类别移除的护栏：注册表、配置、CLI 帮助里都不许再出现；
7. 存储卡：LHM 没有 ``Used Space`` 时用静态分区兜底；读/写历史必须等长。
"""
import pytest

from gui import live_cpu


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _wait_debounce(qapp, ms: int = 300) -> None:
    """等搜索防抖（150ms）落地。"""
    from PySide6.QtTest import QTest

    QTest.qWait(ms)
    qapp.processEvents()


# ------------------------------------------------------------ 1) 重建重连


def test_rebuild_reconnects_live_signals_and_adopts_state(qapp, monkeypatch):
    """外观真的变了 → 重建页面，信号重连到新页并接管旧页状态。"""
    import gui.main_window as mw

    window = mw.MainWindow(auto_collect=False)
    try:
        window.overview._on_live_cpu({"load": 12.0, "sensors_ready": True})
        old_page = window.overview

        # 外观真的改了（密度 standard → large）才会触发重建
        monkeypatch.setattr(mw.prefs, "gui_prefs", lambda: {
            "theme": "light", "density": "large", "zoom": 1.0,
        })
        window.apply_appearance(rebuild=True)  # 保存设置会走这里
        new_page = window.overview
        assert new_page is not old_page
        # 旧页的读数与曲线被接管（不会清零）
        assert new_page._live_load == 12.0
        assert len(new_page._cpu_history) == 1

        # 关键：信号连到新页面，之后的采样能被收到
        live_cpu.worker().sample.emit({"load": 33.0, "sensors_ready": True})
        assert new_page._live_load == 33.0
    finally:
        window._closing = True
        window.close()


def test_appearance_unchanged_does_not_rebuild(qapp, monkeypatch):
    """外观没变（只改了超时/并行度之类）→ 不重设 QSS、不重建页面。"""
    import gui.main_window as mw

    window = mw.MainWindow(auto_collect=False)
    try:
        monkeypatch.setattr(mw.prefs, "gui_prefs", lambda: {
            "theme": "light", "density": "standard", "zoom": 1.0,
        })
        # 先把外观对齐到补丁值（窗口构造时读的是真实配置）
        window.apply_appearance(rebuild=False)
        page = window.overview
        window.apply_appearance(rebuild=True)
        assert window.overview is page          # 没有重建
        assert window._appearance_key()[1] == "standard"
    finally:
        window._closing = True
        window.close()


def test_disconnect_live_is_idempotent(qapp):
    from gui.main_window import MainWindow

    window = MainWindow(auto_collect=False)
    try:
        # 重复断开不能抛异常
        window._disconnect_live(window.overview)
        window._disconnect_live(window.overview)
    finally:
        window._closing = True
        window.close()


# ------------------------------------------------------------ 2) 搜索清空


def test_clearing_search_removes_filter(qapp):
    from gui.main_window import MainWindow

    window = MainWindow(auto_collect=False)
    try:
        window.command_bar.search.setText("显卡")
        _wait_debounce(qapp)                   # 输入走 150ms 防抖
        assert window.overview._query == "显卡"
        window.command_bar.search.clear()      # 点 × 或按 Esc：立即生效
        assert window.overview._query == ""
    finally:
        window._closing = True
        window.close()


def test_search_is_debounced(qapp):
    """连续输入只在停下来之后过滤一次（每次按键原本都要全量重建面板）。"""
    from gui.main_window import MainWindow

    window = MainWindow(auto_collect=False)
    try:
        for text in ("显", "显卡"):
            window.command_bar.search.setText(text)
        assert window.overview._query == ""    # 还没到 150ms
        _wait_debounce(qapp)
        assert window.overview._query == "显卡"
    finally:
        window._closing = True
        window.close()


def test_panel_cards_are_reused_when_content_unchanged(qapp):
    """内容没变的类别卡片必须复用（否则每次渲染都重建 8 张卡）。"""
    from gui.pages.overview import OverviewPage

    class FakeResult:
        data = {"storage": {"磁盘列表": [
            {"型号": "Samsung SSD 980 PRO 1TB", "容量_GB": 931.5, "分区": []},
        ]}}
        errors = []
        warnings = []
        elapsed_seconds = 1.0

    page = OverviewPage()
    page.set_result(FakeResult())
    first = page._panel_cards["storage"][1]

    page.set_result(FakeResult())              # 数据没变
    assert page._panel_cards["storage"][1] is first

    page.update_category("storage", {"磁盘列表": [
        {"型号": "Other Disk", "容量_GB": 100.0, "分区": []},
    ]})
    assert page._panel_cards["storage"][1] is not first   # 数据变了才重建


# ------------------------------------------------------------ 3) 非阻塞启停


class _StubWorker:
    def __init__(self, running: bool):
        self._running = running
        self.started = 0
        self.stopped = 0
        self.waited = 0
        self.closed = 0

    def isRunning(self):  # noqa: N802 - 与 QThread 同名
        return self._running

    def isInterruptionRequested(self):  # noqa: N802
        return False

    def requestInterruption(self):  # noqa: N802
        self._running = False

    def start(self):
        self._running = True
        self.started += 1

    def stop(self, wait_ms: int = 0):
        self.stopped += 1
        if wait_ms:
            self.waited += 1
        self._running = False

    def _close_sensors(self):
        self.closed += 1


def test_stop_live_cpu_does_not_block(monkeypatch):
    stub = _StubWorker(running=True)
    monkeypatch.setattr(live_cpu, "_worker", stub)
    live_cpu.stop_live_cpu()
    assert stub.stopped == 1
    assert stub.waited == 0        # 默认不 wait（GUI 线程不冻结）


def test_stop_live_cpu_waits_only_when_asked(monkeypatch):
    stub = _StubWorker(running=True)
    monkeypatch.setattr(live_cpu, "_worker", stub)
    live_cpu.stop_live_cpu(wait_ms=3000)
    assert stub.waited == 1


def test_pump_restarts_worker_when_wanted(monkeypatch):
    stub = _StubWorker(running=False)
    monkeypatch.setattr(live_cpu, "_worker", stub)
    live_cpu.start_live_cpu()      # 想跑，但线程还在收尾（这里 stub 直接没在跑）
    assert stub.started == 1

    # 已经在跑时 pump 什么都不做
    live_cpu.pump()
    assert stub.started == 1

    # 想要它跑、但它刚被要求停止还没起来 → pump 负责拉起
    stub._running = False
    live_cpu._want_running = True
    live_cpu.pump()
    assert stub.started == 2

    # 不想跑时 pump 不拉起
    stub._running = False
    live_cpu._want_running = False
    live_cpu.pump()
    assert stub.started == 2


# ------------------------------------------------------------ 4) 首轮采集不带传感器


def test_first_collect_disables_lhm_sensors(monkeypatch, qapp):
    import gui.main_window as mw

    captured = {}

    class FakeWorker:
        def __init__(self, enabled, timeout=None, parent=None, lhm_sensors=None):
            captured["lhm_sensors"] = lhm_sensors
            self.started_categories = _FakeSignal()
            self.category_done = _FakeSignal()
            self.collect_finished = _FakeSignal()
            self.error = _FakeSignal()
            self.finished = _FakeSignal()

        def isRunning(self):  # noqa: N802
            return False

        def start(self):
            captured["started"] = True

        def deleteLater(self):  # noqa: N802
            pass

    class _FakeSignal:
        def connect(self, _slot):
            pass

    monkeypatch.setattr(mw, "CollectWorker", FakeWorker)

    window = mw.MainWindow(auto_collect=True)
    try:
        assert window._first_collect is True
        window.start_collect()
        assert captured["lhm_sensors"] is False   # 首轮：只读 SMBIOS，不抢驱动句柄
        assert captured.get("started") is True
    finally:
        window._closing = True
        window.close()


# ------------------------------------------------------------ 5) 重开逐级降级


def test_reopen_falls_back_when_groups_fail(monkeypatch):
    worker = live_cpu.LiveCpuWorker()
    worker._memory_pending = True
    tried = []

    class FakeSession:
        def __init__(self, enable_sensors=True, sensor_groups=()):
            tried.append(tuple(sensor_groups))
            # 只有「基础组」能打开
            self.available = set(sensor_groups) == {"cpu", "motherboard", "gpu"}
            self.error = "" if self.available else "打不开"
            self.is_admin = True

        def close(self):
            pass

    import utils.lhm.session as session_mod

    monkeypatch.setattr(session_mod, "LhmSession", FakeSession)
    worker._reopen_with_memory()

    assert tried[0] == ("cpu", "motherboard", "gpu", "storage", "memory")
    assert tried[-1] == ("cpu", "motherboard", "gpu")
    # 关键：会话不能留成 None（否则 CPU/GPU 读数全灭）
    assert worker._session is not None
    assert worker._session.available is True


# ------------------------------------------------------------ 6) 显示器移除护栏


def test_monitor_category_is_gone():
    from core.constants import ALL_CATEGORIES, CATEGORY_LABELS

    assert "monitor" not in ALL_CATEGORIES
    assert "monitor" not in CATEGORY_LABELS
    assert len(ALL_CATEGORIES) == 8


def test_registered_collectors_have_no_monitor():
    import collectors
    from core.registry import get_all_collectors

    collectors.load_all()
    names = {getattr(c, "name", None) for c in get_all_collectors()}
    assert "monitor" not in names
    # 8 个正式类别都在（别的测试可能额外注册 dummy_*，所以不用等长判断）
    assert {"os", "motherboard", "cpu", "memory", "gpu",
            "storage", "network", "audio"} <= names


def test_config_files_have_no_monitor():
    import pathlib

    for name in ("config/default.yaml", "config.yaml"):
        path = pathlib.Path(name)
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        assert "monitor" not in text, f"{name} 里还残留 monitor"


def test_cli_help_has_no_monitor():
    import pathlib

    text = pathlib.Path("cli/app.py").read_text(encoding="utf-8")
    assert "audio/monitor" not in text


# ------------------------------------------------------------ 7) 存储卡


def test_storage_static_fallback_used_when_lhm_has_no_used_space(qapp):
    from gui.pages.overview import OverviewPage

    class FakeResult:
        data = {"storage": {"磁盘": [
            {"型号": "Samsung SSD 980 PRO 1TB",
             "分区": [{"盘符": "C:", "已用_GB": 750.0, "总计_GB": 1000.0}]},
        ]}}

    page = OverviewPage()
    page.set_result(FakeResult())
    assert page._static_disk_used_percent() == pytest.approx(75.0)

    page._on_live_storage({"storage_disks": [
        {"name": "Samsung SSD 980 PRO 1TB", "used_space": None,
         "read": 1.0, "write": 2.0, "temp": 39.0},
    ]})
    assert page._metric_cards["storage"].value_label.text() == "75%"


def test_storage_histories_stay_equal_length_with_one_sided_values(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    # 只有读有值：两条历史仍必须等长，否则横坐标错位
    page._on_live_storage({"storage_disks": [
        {"name": "X", "used_space": 50.0, "read": 1024.0, "write": None, "temp": 30.0},
    ]})
    assert len(page._disk_read_history) == len(page._disk_write_history) == 1
    assert page._disk_write_history[-1] == 0.0
