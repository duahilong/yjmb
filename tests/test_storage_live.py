"""tests/test_storage_live.py - 存储实时读数与存储卡片（0.9.4）

覆盖：传感器提取（**温度阈值必须过滤**）、C: 盘选择与退路、双曲线卡片渲染。
"""
import pytest

from utils.lhm.storage_live import (
    extract_storage_live,
    format_rate,
    pick_disk,
)


class FakeSnapshot:
    def __init__(self, nodes, available=True):
        self._nodes = nodes
        self.available = available

    def nodes(self, category=None):
        return list(self._nodes)


def _sensor(kind, name, value, unit=""):
    return {"type": kind, "name": name, "value": value, "unit": unit}


def _disk(name, **overrides):
    sensors = [
        _sensor("Load", "Total Activity", overrides.get("activity", 12.0), "%"),
        _sensor("Load", "Used Space", overrides.get("used", 74.0), "%"),
        _sensor("Throughput", "Read Rate", overrides.get("read", 1024.0), "B/s"),
        _sensor("Throughput", "Write Rate", overrides.get("write", 2048.0), "B/s"),
        _sensor("Temperature", "Composite Temperature", overrides.get("temp", 38.0), "°C"),
        _sensor("Temperature", "Warning Temperature", 81.0, "°C"),
        _sensor("Temperature", "Critical Temperature", 84.0, "°C"),
        _sensor("Level", "Life", 93.0, "%"),
    ]
    if overrides.get("no_composite"):
        sensors = [s for s in sensors if s["name"] != "Composite Temperature"]
        sensors.append(_sensor("Temperature", "Temperature #1", 41.0, "°C"))
    return {"name": name, "type": "Storage", "category": "storage",
            "identifier": f"/nvme/{name}", "sensors": sensors, "sub_hardware": []}


def test_extract_basic():
    disks = extract_storage_live(FakeSnapshot([_disk("Samsung SSD 980 PRO 1TB")]))
    assert len(disks) == 1
    disk = disks[0]
    assert disk["activity"] == 12.0
    assert disk["read"] == 1024.0
    assert disk["write"] == 2048.0
    assert disk["temp"] == 38.0          # Composite，不是 81/84 的阈值
    assert disk["life"] == 93.0


def test_temperature_never_uses_thresholds():
    disk = extract_storage_live(FakeSnapshot([_disk("X", no_composite=True)]))[0]
    assert disk["temp"] == 41.0          # 退到 Temperature #1，而不是 Warning/Critical


def test_missing_sensors_are_none():
    node = {"name": "USB Disk", "sensors": [_sensor("Load", "Used Space", 10.0, "%")],
            "category": "storage", "identifier": "/usb/0"}
    disk = extract_storage_live(FakeSnapshot([node]))[0]
    assert disk["activity"] is None
    assert disk["read"] is None
    assert disk["write"] is None
    assert disk["temp"] is None


def test_extract_handles_empty_and_unavailable():
    assert extract_storage_live(None) == []
    assert extract_storage_live(FakeSnapshot([], available=False)) == []
    assert extract_storage_live(FakeSnapshot([])) == []


def test_pick_disk_prefers_system_disk_model():
    disks = extract_storage_live(FakeSnapshot([
        _disk("GXF-512 PRO"),
        _disk("Samsung SSD 980 PRO 1TB"),
    ]))
    picked = pick_disk(disks, "Samsung SSD 980 PRO 1TB")
    assert picked["name"] == "Samsung SSD 980 PRO 1TB"


def test_pick_disk_falls_back_to_first_with_rates():
    disks = extract_storage_live(FakeSnapshot([_disk("Other")]))
    assert pick_disk(disks, "不存在的型号")["name"] == "Other"


def test_pick_disk_none_for_empty():
    assert pick_disk([], "x") is None


def test_format_rate():
    assert format_rate(None) == ""
    assert format_rate(0) == "0 B/s"
    assert format_rate(512) == "512 B/s"
    assert format_rate(2048) == "2.0 KB/s"
    assert format_rate(5 * 1024 * 1024) == "5.0 MB/s"


# ---------------------------------------------------------------- 卡片


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _page_with_system_disk():
    from gui.pages.overview import OverviewPage

    class FakeResult:
        data = {"storage": {"磁盘": [
            {"型号": "GXF-512 PRO", "分区": [{"盘符": "E:"}]},
            {"型号": "Samsung SSD 980 PRO 1TB", "分区": [{"盘符": "C:"}]},
        ]}}

    page = OverviewPage()
    page.set_result(FakeResult())
    return page


def test_storage_card_shows_space_usage_and_two_series(qapp):
    """大数字是**空间占用率**（Used Space），曲线仍是读/写。"""
    page = _page_with_system_disk()
    disks = extract_storage_live(FakeSnapshot([
        _disk("GXF-512 PRO", used=10.0, read=10.0, write=20.0),
        _disk("Samsung SSD 980 PRO 1TB", used=74.0, read=1024.0, write=2048.0),
    ]))
    page._on_live_storage({"storage_disks": disks})

    card = page._metric_cards["storage"]
    assert card.value_label.text() == "74%"            # 选中的是 C: 盘的空间占用
    assert card.subtitle_label.text() == "38 °C"       # 右上角只放温度
    assert page._disk_read_history[-1] == 1024.0
    assert page._disk_write_history[-1] == 2048.0
    assert card.dual_chart is not None


def test_storage_card_names_disk_when_not_system_disk(qapp):
    """C: 盘匹配不上时退到别的盘，副标题必须写明是哪块，不能假装是系统盘。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    disks = extract_storage_live(FakeSnapshot([_disk("GXF-512 PRO")]))
    page._on_live_storage({"storage_disks": disks})
    subtitle = page._metric_cards["storage"].subtitle_label.text()
    # 不显示盘符/型号，但必须标明「这不是系统盘」
    assert subtitle == "38 °C · 非系统盘"
    assert page._live_disk_is_system is False


def test_storage_card_keeps_placeholder_without_usage(qapp):
    """占用率读不到（且静态数据也没有）时保持占位，不显示静态文本。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    before = page._metric_cards["storage"].value_label.text()
    page._on_live_storage({"storage_disks": [{"name": "X", "used_space": None}]})
    assert page._metric_cards["storage"].value_label.text() == before
    assert page._live_disk_used is None


def test_storage_card_progress_label_never_becomes_top_level(qapp):
    """回归：双曲线卡片的 progress_label 不能变成独立顶层窗口（0.9.4 踩过）。

    没有父控件的 QLabel 一旦 ``show()`` 就是独立窗口，会飘在主窗口上面。
    """
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    card = page._metric_cards["storage"]
    assert card.progress_label.parent() is card
    card.set_data("1.59 TB", "3 块磁盘", 0.5, "已用 753 GB / 1.59 TB",
                  history=[1.0], history2=[2.0])
    assert card.progress_label.isHidden()
    assert card.progress_label.parent() is card
