"""GUI shell + new Windows 11 pages + collection worker integration."""
from __future__ import annotations

import json
import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from core.base import BaseCollector
from core.constants import ALL_CATEGORIES, ORDER_MAP
from core.manager import CollectResult


class FakeCollector(BaseCollector):
    def __init__(self, name: str, label: str, data: dict):
        self.name = name
        self.label = label
        self.order = ORDER_MAP[name]
        self._data = data

    def collect(self) -> dict:
        time.sleep(0.005)
        return dict(self._data)


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    app.setStyle("Fusion")
    return app


def _wait_for_result(window, app, timeout: float = 5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        app.processEvents()
        if window._result is not None and window._worker is None:
            return window._result
        time.sleep(0.005)
    raise AssertionError("等待 GUI 采集结果超时")


def _label_texts(widget) -> set[str]:
    from PySide6.QtWidgets import QLabel

    return {label.text() for label in widget.findChildren(QLabel) if label.text()}


def test_main_window_backend_integration(
    qapp, monkeypatch, tmp_path, sample_full_data
):
    from gui import prefs, theme
    from gui.icons import app_icon, app_icon_path
    from gui.main_window import MainWindow

    enabled = list(ALL_CATEGORIES)
    monkeypatch.setattr(prefs, "enabled_categories", lambda: list(enabled))
    monkeypatch.setattr(prefs, "gui_prefs", lambda: {
        "theme": "light", "density": "standard", "on_top": False,
        "zoom": 1.0, "show_labels": True, "show_empty": False,
    })
    monkeypatch.setattr(
        "core.registry.get_all_collectors",
        lambda: [FakeCollector(name, name, sample_full_data[name]) for name in enabled],
    )
    qapp.setStyleSheet(theme.build_qss())

    assert os.path.isfile(app_icon_path())
    icon = app_icon()
    assert not icon.isNull()
    icon_sizes = {(size.width(), size.height()) for size in icon.availableSizes()}
    assert (16, 16) in icon_sizes
    assert (256, 256) in icon_sizes

    window = MainWindow(auto_collect=False)
    try:
        assert not window.windowIcon().isNull()
        window.start_collect()
        result = _wait_for_result(window, qapp)

        assert result.errors == []
        assert set(result.data) == set(enabled)
        assert window.stack.currentWidget() is window.overview

        texts = _label_texts(window.overview)
        assert not any(label.startswith("本机 ·") for label in texts)

        assert "NVIDIA GeForce RTX 2080 Ti" in texts
        assert "Intel UHD Graphics" in texts
        assert "Intel Wi-Fi 6E AX211" in texts
        assert "Realtek 2.5GbE" in texts
        assert "Samsung SSD 980 PRO 1TB" in texts
        assert "WDC WD20EZAZ-00GGJB0" in texts
        assert "通道 A · Golden Empire · DDR5-7200" in texts
        assert "通道 B · Golden Empire · DDR5-7200" in texts
        assert "显示器" not in texts
        assert "G322U" not in texts

        # All four overview metric cards must share one fixed height.
        assert all(
            card.minimumHeight() == card.maximumHeight()
            for card in window.overview._metric_cards.values()
        )
        window.show()
        qapp.processEvents()
        assert window.navigation.width() <= 200
        for card in window.overview._metric_cards.values():
            assert card.value_label.height() >= card.value_label.sizeHint().height()

        # Compact rows must not collapse to a tiny width and wrap to huge heights.
        first_card = window.overview._left_panel._cards_layout.itemAt(0).widget()
        first_row = first_card.devices_layout.itemAt(0).widget()
        assert first_row.sizeHint().height() < 80
        assert not hasattr(window.overview._left_panel, "_scroll")

        # Navigation to a scalar detail page.
        window.navigate("cpu")
        assert window.stack.currentWidget() is window.detail
        assert window.detail._title.text() == "处理器"
        assert "名称" in _label_texts(window.detail)

        # Navigation to a multi-device detail page.
        window.navigate("memory")
        assert window.detail._title.text() == "内存"
        assert "内存条详情" in _label_texts(window.detail)

        # Search switches back to overview and filters content.
        # 输入走 150ms 防抖（0.9.3 性能优化），所以要等一下再断言。
        from PySide6.QtTest import QTest

        window.command_bar.search.setText("通道 B")
        QTest.qWait(300)
        qapp.processEvents()
        assert window.stack.currentWidget() is window.overview
        assert "通道 B" in " ".join(_label_texts(window.overview))
        window.command_bar.search.clear()   # 清空立即生效（不防抖）
        qapp.processEvents()
        assert window.overview._query == ""

        # Export remains wired to the shared CollectResult.
        export_path = tmp_path / "export.json"
        monkeypatch.setattr(
            "gui.main_window.QFileDialog.getSaveFileName",
            lambda *args, **kwargs: (str(export_path), "JSON 文件 (*.json)"),
        )
        window.export_json()
        payload = json.loads(export_path.read_text(encoding="utf-8"))
        assert set(payload["data"]) == set(enabled)
        assert payload["errors"] == []

        # A second refresh creates a new result and keeps the UI usable.
        first_result = result
        window.start_collect()
        second_result = _wait_for_result(window, qapp)
        assert second_result is not first_result
        assert second_result.errors == []
    finally:
        window.close()
        qapp.processEvents()


def test_memory_names_use_channel_and_vendor():
    from gui import values

    assert values.memory_slot_label("Controller0-DIMMA1") == "通道 A"
    assert values.memory_slot_label("Controller1-DIMMB1") == "通道 B"
    assert values.memory_device_name({
        "插槽": "Controller0-DIMMA1",
        "厂商": "Golden Empire",
        "型号": "DDR5-7200",
    }) == "通道 A · Golden Empire · DDR5-7200"


def test_overview_cpu_row_does_not_repeat_cores_and_threads():
    """回归：CPU 行曾在右上角显示「24 核 · 24 线程」，下方 spec 又重复一遍。

    summary 已经展示核心/线程，spec 只应放补充信息（频率）。
    """
    from gui.pages.overview import OverviewPage

    summary, devices = OverviewPage._category_content("cpu", {
        "名称": "Genuine Intel(R) 0000",
        "核心数": 24,
        "线程数": 24,
        "基础频率_MHz": 1690,
    })
    assert summary == "24 核 · 24 线程"
    assert devices[0][1] == "1.69 GHz"
    assert "核" not in devices[0][1]
    assert "线程" not in devices[0][1]


def test_overview_cpu_row_without_frequency():
    """没有频率时 spec 应为空，而不是回退去重复 summary。"""
    from gui.pages.overview import OverviewPage

    summary, devices = OverviewPage._category_content("cpu", {
        "名称": "Intel Core i7",
        "核心数": 8,
        "线程数": 16,
    })
    assert summary == "8 核 · 16 线程"
    assert devices[0][1] == ""


def test_overview_motherboard_does_not_repeat_chipset():
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    summary, devices = page._category_content("motherboard", {
        "厂商": "Micro-Star",
        "型号": "Z790MPOWER",
        "芯片组": "Intel Z790",
        "BIOS_版本": "P.60",
        "UEFI": True,
    })
    assert summary == "Intel Z790"
    # 没给日期时不能凭空多出括号；UEFI 支持不再占位（右列太窄会折行）
    assert devices[0][1] == "BIOS P.60"


def test_overview_motherboard_shows_bios_date():
    """总览「主板」卡片要带上 BIOS 出厂日期——判断固件是否需要更新就看它。"""
    from gui.pages.overview import OverviewPage

    _summary, devices = OverviewPage._category_content("motherboard", {
        "厂商": "Galaxy Microsystems Ltd.",
        "型号": "H510M LIGHTXY",
        "芯片组": "Intel H510",
        "BIOS_版本": "5.19",
        "BIOS_日期": "2022-06-17",
        "UEFI": True,
    })
    assert devices[0][1] == "BIOS 5.19（2022-06-17）"


def test_overview_motherboard_without_bios_version_but_with_date():
    from gui.pages.overview import OverviewPage

    _summary, devices = OverviewPage._category_content("motherboard", {
        "厂商": "Micro-Star",
        "型号": "Z790MPOWER",
        "BIOS_日期": "2026-09-24",
        "UEFI": True,
    })
    # 没有版本号时不显示日期（括号会挂空）
    assert devices[0][1] == ""

    # 真正跑传统 BIOS 时才提示，那才是异常点
    _s, legacy = OverviewPage._category_content("motherboard", {
        "厂商": "Micro-Star", "型号": "Z790MPOWER", "BIOS_版本": "P.60", "UEFI": False,
    })
    assert legacy[0][1] == "BIOS P.60 · 传统 BIOS"


def test_motherboard_chipset_metric_is_concise():
    from gui.pages.detail import CategoryDetailPage

    assert CategoryDetailPage._short_chipset(
        "Intel(R) LPC Controller/eSPI Controller - 7A04"
    ) == "Intel LPC / eSPI"
    assert CategoryDetailPage._short_chipset("AMD FCH Controller") == "AMD FCH"
    assert CategoryDetailPage._short_chipset("Intel Z790 Chipset") == "Intel Z790"


def test_navigation_does_not_create_top_level_widgets(qapp, monkeypatch, sample_full_data):
    from gui import prefs, theme
    from gui.main_window import MainWindow

    monkeypatch.setattr(prefs, "gui_prefs", lambda: {
        "theme": "light", "density": "standard", "on_top": False,
        "zoom": 1.0, "show_labels": True, "show_empty": False,
    })
    qapp.setStyleSheet(theme.build_qss())
    window = MainWindow(auto_collect=False)
    result = CollectResult(data=sample_full_data, errors=[], warnings=[], elapsed_seconds=1.73)
    window._result = result
    window.overview.set_result(result)
    window.detail.set_result(result)
    window.show()
    qapp.processEvents()
    baseline = sum(1 for widget in qapp.topLevelWidgets() if widget.isVisible())
    for category in ALL_CATEGORIES:
        window.navigate(category)
        qapp.processEvents()
    after = sum(1 for widget in qapp.topLevelWidgets() if widget.isVisible())
    assert after <= baseline + 1
    window.close()


def test_settings_save_failure_is_reported(qapp, monkeypatch):
    from gui import prefs, theme
    from gui.pages.settings import SettingsPage

    monkeypatch.setattr(prefs, "display_map", lambda: {name: True for name in ALL_CATEGORIES})
    monkeypatch.setattr(prefs, "get_gui_prefs", lambda: {
        "theme": "light", "density": "standard", "on_top": False,
        "show_labels": True, "show_empty": False,
    })
    monkeypatch.setattr(prefs, "get_parallel", lambda: True)
    monkeypatch.setattr(prefs, "get_timeout", lambda: 10)
    monkeypatch.setattr(prefs, "set_display", lambda values: True)
    monkeypatch.setattr(prefs, "set_gui_prefs", lambda values: False)
    monkeypatch.setattr(prefs, "set_parallel", lambda value: True)
    monkeypatch.setattr(prefs, "set_timeout", lambda value: True)
    qapp.setStyleSheet(theme.build_qss())

    page = SettingsPage()
    emitted = []
    page.settings_changed.connect(lambda: emitted.append(True))
    assert page.save_settings() is False
    assert emitted == []
    assert not page._feedback.isHidden()
    assert "保存失败" in page._feedback.message_label.text()


def test_overview_empty_and_pending_states(qapp):
    from gui import theme
    from gui.pages.overview import OverviewPage

    qapp.setStyleSheet(theme.build_qss())
    page = OverviewPage()
    page.set_pending(["cpu", "memory"])
    assert "正在采集" in " ".join(_label_texts(page))
    page.clear_result()
    assert "已关闭全部类别" in " ".join(_label_texts(page))
    page.show_error("测试错误")
    assert "测试错误" in " ".join(_label_texts(page))
