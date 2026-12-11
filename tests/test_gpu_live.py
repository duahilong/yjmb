"""tests/test_gpu_live.py - 显卡实时读数提取（0.9.4）

总览显卡卡要三样：占用曲线、温度/风扇、显存占用百分比。这里用假快照钉住
传感器名与回退规则——LHM 的显卡节点名字因厂商而异，判据写错就会一直读到 None。
"""
import pytest

from utils.lhm.gpu_live import extract_gpu_live


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


class FakeSnapshot:
    def __init__(self, nodes, available=True):
        self._nodes = nodes
        self.available = available

    def nodes(self, category=None):
        return list(self._nodes)


def _sensor(kind, name, value, unit=""):
    return {"type": kind, "name": name, "value": value, "unit": unit}


def _node(name, sensors):
    return {"name": name, "type": "GpuNvidia", "category": "gpu",
            "sensors": sensors, "sub_hardware": []}


def _nvidia(**overrides):
    sensors = [
        _sensor("Temperature", "GPU Core", 45.0, "°C"),
        _sensor("Temperature", "GPU Hot Spot", 55.0, "°C"),
        _sensor("Fan", "GPU Fan 1", 1000.0, "RPM"),
        _sensor("Fan", "GPU Fan 2", 311.0, "RPM"),
        _sensor("Load", "GPU Core", 12.0, "%"),
        _sensor("Load", "GPU Memory", 31.0, "%"),
        _sensor("SmallData", "GPU Memory Used", 3400.0, "B"),
        _sensor("SmallData", "GPU Memory Total", 11264.0, "B"),
    ]
    sensors.extend(overrides.get("extra", []))
    return _node(overrides.get("name", "NVIDIA GeForce RTX 2080 Ti"), sensors)


def test_extract_basic_readings():
    data = extract_gpu_live(FakeSnapshot([_nvidia()]))
    assert data["name"] == "NVIDIA GeForce RTX 2080 Ti"
    assert data["load"] == 12.0
    assert data["temp"] == 45.0
    assert data["fan"] == 1311.0          # 多风扇求和
    assert data["vram_pct"] == 31.0


def test_vram_percent_falls_back_to_used_over_total():
    node = _nvidia()
    node["sensors"] = [s for s in node["sensors"]
                       if not (s["type"] == "Load" and s["name"] == "GPU Memory")]
    data = extract_gpu_live(FakeSnapshot([node]))
    assert data["vram_pct"] == pytest.approx(3400.0 / 11264.0 * 100.0)


def test_temperature_falls_back_to_hot_spot():
    node = _nvidia()
    node["sensors"] = [s for s in node["sensors"]
                       if not (s["type"] == "Temperature" and s["name"] == "GPU Core")]
    data = extract_gpu_live(FakeSnapshot([node]))
    assert data["temp"] == 55.0


def test_picks_discrete_over_igpu_even_when_igpu_comes_first():
    """有独显就显示独显（自带显存 +3 分），哪怕核显排在前面。"""
    igpu = _node("Intel(R) UHD Graphics", [
        _sensor("Load", "D3D 3D", 7.0, "%"),
        _sensor("Temperature", "GPU Core", 40.0, "°C"),
    ])
    data = extract_gpu_live(FakeSnapshot([igpu, _nvidia()]))
    assert data["name"] == "NVIDIA GeForce RTX 2080 Ti"
    assert data["discrete"] is True
    assert data["load"] == 12.0
    assert data["load_source"] == "core"


def test_igpu_only_falls_back_to_d3d_load_and_marks_source():
    """没有独显时退而求其次显示核显：占用取 D3D 3D，并如实标注来源。"""
    igpu = _node("Intel(R) UHD Graphics", [
        _sensor("Load", "D3D 3D", 7.0, "%"),
        _sensor("Load", "D3D Copy", 1.0, "%"),
        _sensor("Temperature", "GPU Core", 40.0, "°C"),
    ])
    data = extract_gpu_live(FakeSnapshot([igpu]))
    assert data["name"] == "Intel(R) UHD Graphics"
    assert data["discrete"] is False
    assert data["load"] == 7.0
    assert data["load_source"] == "d3d"
    assert data["temp"] == 40.0
    assert data["fan"] is None          # 核显没有自己的风扇传感器
    assert data["vram_pct"] is None     # 用系统内存，没有显存百分比


def test_node_without_any_load_returns_none_load():
    """连 D3D 都没有的节点：其他字段照读，占用留 None（界面退回静态）。"""
    node = _node("Some GPU", [_sensor("Temperature", "GPU Core", 40.0, "°C")])
    data = extract_gpu_live(FakeSnapshot([node]))
    assert data["load"] is None
    assert data["load_source"] is None
    assert data["temp"] == 40.0


def test_returns_none_for_unavailable_snapshot():
    assert extract_gpu_live(None) is None
    assert extract_gpu_live(FakeSnapshot([], available=False)) is None
    assert extract_gpu_live(FakeSnapshot([])) is None


def test_missing_sensors_are_none_not_zero():
    node = _node("NVIDIA", [_sensor("Load", "GPU Core", 20.0, "%")])
    data = extract_gpu_live(FakeSnapshot([node]))
    assert data["load"] == 20.0
    assert data["temp"] is None
    assert data["fan"] is None        # 一个风扇传感器都没有 → None（不是 0）
    assert data["vram_pct"] is None


def test_zero_rpm_fan_is_reported_as_zero():
    """风扇停转（0 RPM）是事实，照实报 0，不当作「没读到」。"""
    node = _nvidia()
    node["sensors"] = [s for s in node["sensors"] if s["type"] != "Fan"]
    node["sensors"].append(_sensor("Fan", "GPU Fan 1", 0.0, "RPM"))
    data = extract_gpu_live(FakeSnapshot([node]))
    assert data["fan"] == 0.0


def test_overview_gpu_card_shows_live_values(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_cpu({
        "load": 10.0,
        "gpu_name": "NVIDIA GeForce RTX 2080 Ti",
        "gpu_load": 12.0,
        "gpu_temp": 45.0,
        "gpu_fan": 1311.0,
        "gpu_vram_pct": 31.0,
    })
    card = page._metric_cards["gpu"]
    assert card.value_label.text() == "12%"
    assert card.subtitle_label.text() == "45 °C · 1311 RPM · 显存 31%"
    assert page._gpu_history[-1] == 12.0


def test_overview_gpu_card_keeps_static_when_no_live_load(qapp):
    """没有实时占用（连 D3D 都没有）时不动卡片，静态回退照旧。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    before = page._metric_cards["gpu"].value_label.text()
    page._on_live_cpu({"load": 10.0, "gpu_name": None, "gpu_load": None})
    assert page._metric_cards["gpu"].value_label.text() == before
    assert page._live_gpu_load is None


def test_overview_gpu_card_marks_d3d_load_for_igpu(qapp):
    """核显：数值照显示，但右上角必须标「3D 负载」，不冒充整卡占用。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_cpu({
        "load": 10.0,
        "gpu_name": "Intel(R) UHD Graphics",
        "gpu_discrete": False,
        "gpu_load": 7.0,
        "gpu_load_source": "d3d",
        "gpu_temp": 40.0,
    })
    card = page._metric_cards["gpu"]
    assert card.value_label.text() == "7%"
    assert card.subtitle_label.text().startswith("3D 负载")
