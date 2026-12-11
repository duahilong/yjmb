"""tests/test_memory_card.py - 总览内存卡片与 DIMM 温度提取

内存卡片与 CPU 卡片同一套样式：大数字=占用百分比、右上角=每根内存条的温度、
底部=占用曲线。这里覆盖两点：
1. 只有 ``DIMM #N`` 才是真温度，``Thermal Sensor High Limit`` 之类阈值不能混进来
2. 有几根内存条就显示几个温度（0 / 1 / 2 根）
"""
import pytest

from PySide6.QtWidgets import QApplication

from utils.lhm.memory_info import (
    count_dimm_nodes,
    extract_dimm_temps,
    extract_memory_load,
    is_dimm_temperature,
)


class FakeSnapshot:
    """最小可用的 LHM 快照替身：只要 nodes() / available。"""

    def __init__(self, nodes, available=True):
        self._nodes = nodes
        self.available = available

    def nodes(self, category=None):
        return list(self._nodes)


def _mem_node(name, sensors):
    return {"name": name, "identifier": "/memory", "sensors": sensors}


def _temp(name, value):
    return {"type": "Temperature", "name": name, "value": value, "unit": "°C"}


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


# ------------------------------------------------------------------ 提取层


def test_only_dimm_readings_count_as_temperature():
    assert is_dimm_temperature("DIMM #0")
    assert is_dimm_temperature("DIMM #2")
    assert is_dimm_temperature("DIMM 1")
    # 阈值与分辨率不是读数
    assert not is_dimm_temperature("Thermal Sensor High Limit")
    assert not is_dimm_temperature("Thermal Sensor Low Limit")
    assert not is_dimm_temperature("Temperature Sensor Resolution")
    assert not is_dimm_temperature("")


def test_extract_two_dimm_temps():
    snapshot = FakeSnapshot([
        _mem_node("Total Memory", [{"type": "Load", "name": "Memory", "value": 41.2}]),
        _mem_node("Golden Empire (#0)", [
            _temp("DIMM #0", 30.5),
            _temp("Thermal Sensor High Limit", 55.0),
            _temp("Temperature Sensor Resolution", 0.25),
        ]),
        _mem_node("Golden Empire (#2)", [
            _temp("DIMM #2", 29.25),
            _temp("Thermal Sensor Critical High Limit", 85.0),
        ]),
    ])
    assert extract_dimm_temps(snapshot) == [
        {"name": "DIMM #0", "value": 30.5, "index": 0, "node": "Golden Empire (#0)"},
        {"name": "DIMM #2", "value": 29.25, "index": 2, "node": "Golden Empire (#2)"},
    ]


def test_extract_single_dimm_temp():
    snapshot = FakeSnapshot([
        _mem_node("Golden Empire (#0)", [_temp("DIMM #0", 33.0)]),
    ])
    assert extract_dimm_temps(snapshot) == [
        {"name": "DIMM #0", "value": 33.0, "index": 0, "node": "Golden Empire (#0)"},
    ]


def test_extract_no_temperature_returns_empty():
    snapshot = FakeSnapshot([
        _mem_node("Total Memory", [{"type": "Load", "name": "Memory", "value": 50.0}]),
    ])
    assert extract_dimm_temps(snapshot) == []


def test_extract_temps_sorted_by_dimm_index():
    snapshot = FakeSnapshot([
        _mem_node("A (#2)", [_temp("DIMM #2", 29.0)]),
        _mem_node("B (#0)", [_temp("DIMM #0", 31.0)]),
    ])
    assert [item["name"] for item in extract_dimm_temps(snapshot)] == ["DIMM #0", "DIMM #2"]


def test_extract_handles_unavailable_snapshot():
    assert extract_dimm_temps(None) == []


def test_count_dimm_nodes_ignores_aggregate_nodes():
    snapshot = FakeSnapshot([
        _mem_node("Virtual Memory", []),
        _mem_node("Total Memory", []),
        _mem_node("Golden Empire - CL16-18-18D4-3000 (#0)", []),
        _mem_node("Golden Empire - CL16-18-18D4-3000 (#2)", []),
    ])
    assert count_dimm_nodes(snapshot) == 2
    assert count_dimm_nodes(None) == 0
    assert count_dimm_nodes(FakeSnapshot([], available=False)) == 0
    assert extract_dimm_temps(FakeSnapshot([], available=False)) == []


def test_extract_memory_load():
    snapshot = FakeSnapshot([
        _mem_node("Total Memory", [
            {"type": "Data", "name": "Memory Used", "value": 18.8},
            {"type": "Load", "name": "Memory", "value": 41.23},
        ]),
        _mem_node("Golden Empire (#0)", [_temp("DIMM #0", 30.0)]),
    ])
    assert extract_memory_load(snapshot) == 41.2


def test_extract_memory_load_missing():
    assert extract_memory_load(None) is None
    assert extract_memory_load(FakeSnapshot([])) is None


# ------------------------------------------------------------------ 卡片文案


def test_memory_card_shows_two_temps(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_memory({
        "memory_load": 41.0,
        "memory_temps": [{"name": "DIMM #0", "value": 30.5},
                         {"name": "DIMM #2", "value": 29.25}],
    })
    card = page._metric_cards["memory"]
    assert card.value_label.text() == "41%"
    subtitle = card.subtitle_label.text()
    assert "30.5" in subtitle and "29.2" in subtitle  # 29.25 按 .1f 舍入后是 29.2
    assert subtitle.count("°C") == 2


def test_memory_card_shows_one_temp(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_memory({
        "memory_load": 55.0,
        "memory_temps": [{"name": "DIMM #0", "value": 33.0, "index": 0}],
    })
    subtitle = page._metric_cards["memory"].subtitle_label.text()
    # 没有静态内存条数据 → 不猜通道，标 LHM 编号
    assert subtitle == "DIMM #0 33.0 °C"


def test_memory_card_labels_temps_with_static_channels(qapp):
    """有静态内存条数据时，用插槽名（通道 A / 通道 B）标注每根的温度。"""
    from gui.pages.overview import OverviewPage

    class FakeResult:
        data = {"memory": {"内存条": [
            {"插槽": "DIMM_A1", "容量_GB": "24.0"},
            {"插槽": "DIMM_B1", "容量_GB": "24.0"},
        ]}}

    page = OverviewPage()
    page.set_result(FakeResult())
    page._on_live_memory({
        "memory_load": 41.0,
        "memory_temps": [
            {"name": "DIMM #0", "value": 33.0, "index": 0},
            {"name": "DIMM #2", "value": 31.8, "index": 2},
        ],
    })
    subtitle = page._metric_cards["memory"].subtitle_label.text()
    assert subtitle == "A 33.0 °C · B 31.8 °C"


def test_memory_card_falls_back_when_stick_count_differs(qapp):
    """静态条数与实时条数对不上（混合有/无热敏电阻）→ 标 LHM 编号，不猜通道。"""
    from gui.pages.overview import OverviewPage

    class FakeResult:
        data = {"memory": {"内存条": [{"插槽": "DIMM_A1"}]}}

    page = OverviewPage()
    page.set_result(FakeResult())
    page._on_live_memory({
        "memory_load": 41.0,
        "memory_temps": [
            {"name": "DIMM #0", "value": 33.0, "index": 0},
            {"name": "DIMM #2", "value": 31.8, "index": 2},
        ],
    })
    subtitle = page._metric_cards["memory"].subtitle_label.text()
    assert subtitle == "DIMM #0 33.0 °C · DIMM #2 31.8 °C"


def test_memory_card_uses_index_when_name_missing(qapp):
    """温度条目没带 name 时用 index 兜底成 ``DIMM #N``。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_memory({
        "memory_load": 41.0,
        "memory_temps": [{"value": 33.0, "index": 2}],
    })
    assert page._metric_cards["memory"].subtitle_label.text() == "DIMM #2 33.0 °C"


def test_memory_card_dimm_nodes_without_sensors(qapp):
    """SPD 读到了内存条、但它没有热敏电阻：显示硬件结论，不甩锅权限。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_memory({
        "memory_load": 75.0, "memory_temps": [], "dimm_count": 2,
        "mem_spd_sampled": True, "mem_temp_expected": False, "is_admin": True,
    })
    subtitle = page._metric_cards["memory"].subtitle_label.text()
    assert subtitle == "内存条无温度传感器"
    assert "管理员" not in subtitle


def test_memory_card_dimm_sensor_present_but_unreadable_not_admin(qapp):
    """传感器在、值读不出来，且不是管理员 → 才说「需管理员权限」。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_memory({
        "memory_load": 75.0, "memory_temps": [], "dimm_count": 2,
        "mem_spd_sampled": True, "mem_temp_expected": True, "is_admin": False,
    })
    assert "管理员" in page._metric_cards["memory"].subtitle_label.text()


def test_memory_card_dimm_sensor_unreadable_as_admin_points_to_driver(qapp):
    """管理员下仍读不到 DIMM 温度 → 提示 PawnIO 驱动，而不是胡说权限。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_memory({
        "memory_load": 75.0, "memory_temps": [], "dimm_count": 2,
        "mem_spd_sampled": True, "mem_temp_expected": True, "is_admin": True,
    })
    subtitle = page._metric_cards["memory"].subtitle_label.text()
    assert "PawnIO" in subtitle


def test_memory_card_no_dimm_nodes_on_other_machine(qapp):
    """对照机现象：memory 组开了却一个内存条节点都没有。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_memory({
        "memory_load": 49.0, "memory_temps": [], "dimm_count": 0,
        "mem_spd_sampled": True, "mem_temp_expected": False, "is_admin": False,
    })
    assert "管理员" in page._metric_cards["memory"].subtitle_label.text()


def test_memory_card_silent_when_spd_not_sampled(qapp):
    """没采 SPD（默认 memory_spd=false）时不提温度，也不谎报缺权限。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_memory({"memory_load": 40.0, "memory_temps": None, "dimm_count": None,
                          "mem_spd_sampled": False})
    subtitle = page._metric_cards["memory"].subtitle_label.text()
    assert subtitle == ""

    # 老载荷（完全没有这些字段）走同一分支
    page._on_live_memory({"memory_load": 40.0})
    assert page._metric_cards["memory"].subtitle_label.text() == ""


def test_memory_card_history_is_bounded(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    for _ in range(100):
        page._on_live_memory({"memory_load": 40.0, "memory_temps": None})
    assert len(page._mem_history) == 60


def test_memory_card_has_chart_like_cpu(qapp):
    from gui.components import MetricCard

    card = MetricCard("memory", "内存", "—", "", chart=True, meta_in_header=True)
    assert card.chart is not None
    assert card._meta_in_header is True
    assert card.progress is None
