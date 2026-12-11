"""tests/test_portability_fixes.py - 跨机器通用性修复（0.9.3 审查 Top 1 / Top 2）

覆盖：
- Top 1「不显示假数据、不永久占位」：传感器掉线清零、卡片三态文案、缺 psutil 报错；
- Top 2「去掉厂商与命名假设」：CPU 温度兜底、AMD 芯片组不贴 Intel、显卡关键词归一化、
  GPU 选卡看可读性、存储选盘不误配、风扇 only_one 不冒充 CPU 风扇。
"""
import pytest

from utils import chipset
from utils.lhm.gpu_live import extract_gpu_live
from utils.lhm.storage_live import pick_disk


# ------------------------------------------------------------ 假快照


class FakeSnapshot:
    def __init__(self, nodes, available=True):
        self._nodes = nodes
        self.available = available

    def nodes(self, category=None):
        return list(self._nodes)

    def sensors(self, category, sensor_type=None):
        found = []
        for node in self.nodes(category):
            for sensor in node.get("sensors") or ():
                if sensor_type is None or sensor.get("type") == sensor_type:
                    found.append(sensor)
        return found


def _sensor(kind, name, value, unit=""):
    return {"type": kind, "name": name, "value": value, "unit": unit}


def _node(name, sensors, category="gpu", identifier="/x/0"):
    return {"name": name, "category": category, "identifier": identifier,
            "sensors": sensors, "sub_hardware": []}


# ------------------------------------------------------------ Top 2：芯片组


def test_amd_chipset_is_not_labelled_intel():
    assert chipset.infer_from_model("B450M MORTAR") == "AMD B450"
    assert chipset.infer_from_model("X370 GAMING") == "AMD X370"
    assert chipset.infer_from_model("X870 AORUS") == "AMD X870"
    assert chipset.infer_from_model("A620M") == "AMD A620"


def test_intel_chipset_still_recognised():
    assert chipset.infer_from_model("Z790MPOWER") == "Intel Z790"
    assert chipset.infer_from_model("B760M DS3H") == "Intel B760"
    assert chipset.infer_from_model("H610M") == "Intel H610"


def test_unknown_chipset_is_not_guessed():
    # 扫不到已知型号 → None（界面显示「未知」），绝不默认贴 Intel
    assert chipset.infer_from_model("MPOWER") is None
    assert chipset.infer_from_model("") is None
    assert chipset.infer_from_model("Z9999 BOARD") is None


def test_chipset_tables_do_not_overlap():
    assert not (chipset.AMD_CHIPSETS & chipset.INTEL_CHIPSETS)


def test_normalize_name_keeps_special_cases():
    assert chipset.normalize_name("AMD FCH Controller") == "AMD FCH"
    assert chipset.normalize_name(
        "Intel(R) LPC Controller/eSPI Controller - 7A04") == "Intel LPC / eSPI"
    # 认不出来就原样返回，交给调用方
    assert chipset.normalize_name("Some Random Device") == "Some Random Device"


def test_motherboard_collector_uses_shared_rules():
    from collectors.motherboard import MotherboardCollector

    assert MotherboardCollector._infer_chipset_from_model("B450") == "AMD B450"
    assert MotherboardCollector._infer_chipset_from_model("Z790MPOWER") == "Intel Z790"


def test_detail_short_chipset_matches_collector():
    from gui.pages.detail import CategoryDetailPage

    assert CategoryDetailPage._short_chipset("AMD B450 Chipset") == "AMD B450"
    assert CategoryDetailPage._short_chipset("Intel Z790 Chipset") == "Intel Z790"


# ------------------------------------------------------------ Top 2：显卡分类


def test_gpu_classification_normalizes_trademarks():
    from collectors.gpu import GPUCollector

    collector = GPUCollector()
    # 旧实现：Arc A770 因 (TM) 匹配不上 → 未知；Arc A380 命中 "arc a3" → 误判核显
    assert collector._classify_gpu(
        "Intel(R) Arc(TM) A770 Graphics", "Intel Corporation", None) == "独显"
    assert collector._classify_gpu("Intel Arc A380", "", None) == "独显"
    assert collector._classify_gpu(
        "Intel(R) Arc(TM) Graphics", "Intel Corporation", None) == "核显"
    assert collector._classify_gpu(
        "AMD Radeon(TM) RX 7900 XTX", "AMD", None) == "独显"
    assert collector._classify_gpu(
        "AMD Radeon Graphics", "Advanced Micro Devices, Inc.", None) == "核显"
    assert collector._classify_gpu(
        "Video Controller (VGA Compatible)", "", None) == "未知"


# ------------------------------------------------------------ Top 2：GPU 选卡看可读性


def test_gpu_pick_falls_back_to_readable_node():
    dead_dgpu = _node("NVIDIA GeForce RTX 4080", [
        _sensor("SmallData", "GPU Memory Total", None),
        _sensor("Load", "GPU Core", None),
        _sensor("Temperature", "GPU Core", None),
    ])
    igpu = _node("Intel(R) UHD Graphics 770", [
        _sensor("Load", "D3D 3D", 7.0),
        _sensor("Temperature", "GPU Core", 40.0),
    ])
    data = extract_gpu_live(FakeSnapshot([dead_dgpu, igpu]))
    assert data["name"] == "Intel(R) UHD Graphics 770"   # 独显读不到 → 用能读到的
    assert data["load"] == 7.0
    assert data["load_source"] == "d3d"


def test_gpu_pick_keeps_discrete_when_readable():
    dgpu = _node("NVIDIA GeForce RTX 2080 Ti", [
        _sensor("SmallData", "GPU Memory Total", 11264.0),
        _sensor("Load", "GPU Core", 12.0),
    ])
    igpu = _node("Intel(R) UHD Graphics", [_sensor("Load", "D3D 3D", 7.0)])
    data = extract_gpu_live(FakeSnapshot([igpu, dgpu]))
    assert data["name"] == "NVIDIA GeForce RTX 2080 Ti"
    assert data["discrete"] is True


# ------------------------------------------------------------ Top 2：存储选盘


def _disk(name, total=None, read=1.0, temp=35.0):
    return {"name": name, "identifier": f"/nvme/{name}", "read": read, "write": 2.0,
            "temp": temp, "used_space": 50.0, "total_space": total}


def test_pick_disk_prefers_exact_normalized_match():
    disks = [_disk("Samsung SSD 980 PRO 2TB"), _disk("Samsung SSD 980 PRO 1TB")]
    picked = pick_disk(disks, "Samsung SSD 980 PRO 1TB")
    assert picked["name"] == "Samsung SSD 980 PRO 1TB"
    assert picked["matched"] is True
    assert picked["ambiguous"] is False


def test_pick_disk_tolerates_trademark_marks():
    picked = pick_disk([_disk("Samsung(R) SSD 980 PRO  1TB")], "Samsung SSD 980 PRO 1TB")
    assert picked["matched"] is True


def test_pick_disk_uses_capacity_to_disambiguate():
    disks = [_disk("Samsung SSD 980 PRO 1TB", 1000.0),
             _disk("Samsung SSD 980 PRO 1TB", 2000.0)]
    picked = pick_disk(disks, "Samsung SSD 980 PRO 1TB", capacity_hint=2000.0)
    assert picked["total_space"] == 2000.0
    assert picked["ambiguous"] is False


def test_pick_disk_marks_ambiguous_when_indistinguishable():
    disks = [_disk("Samsung SSD 980 PRO 1TB"), _disk("Samsung SSD 980 PRO 1TB")]
    picked = pick_disk(disks, "Samsung SSD 980 PRO 1TB")
    assert picked["matched"] is True
    assert picked["ambiguous"] is True


def test_pick_disk_fallback_is_marked_unmatched():
    picked = pick_disk([_disk("Other Disk", 500.0)], "Samsung SSD 980 PRO 1TB")
    assert picked["matched"] is False


# ------------------------------------------------------------ Top 2：CPU 传感器兜底


def test_cpu_sensor_falls_back_to_other_names():
    from gui.live_cpu import _cpu_sensor

    snapshot = FakeSnapshot([_node("AMD Ryzen 9", [
        _sensor("Temperature", "Core (Tctl/Tdie)", 61.5),
        _sensor("Temperature", "Warning Temperature", 90.0),
    ], category="cpu")])
    value, name = _cpu_sensor(snapshot, "Temperature")
    assert value == 61.5
    assert name == "Core (Tctl/Tdie)"      # 阈值被过滤，兜底命中


def test_cpu_sensor_prefers_cpu_package():
    from gui.live_cpu import _cpu_sensor

    snapshot = FakeSnapshot([_node("Intel", [
        _sensor("Temperature", "Core #1", 40.0),
        _sensor("Temperature", "CPU Package", 46.0),
    ], category="cpu")])
    value, name = _cpu_sensor(snapshot, "Temperature")
    assert (value, name) == (46.0, "CPU Package")


def test_cpu_sensor_never_returns_thresholds():
    from gui.live_cpu import _cpu_sensor

    snapshot = FakeSnapshot([_node("X", [
        _sensor("Temperature", "Critical Temperature", 100.0),
    ], category="cpu")])
    assert _cpu_sensor(snapshot, "Temperature") == (None, None)


# ------------------------------------------------------------ Top 1：假数据 / 占位


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def test_sensor_dropout_clears_card_values(qapp):
    """传感器掉线（payload 给 None）时必须清零，不能继续显示旧值。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_cpu({"load": 10.0, "temp": 46.0, "fan": 1200.0, "power": 40.0,
                       "sensors_ready": True})
    assert page._live_temp == 46.0

    page._on_live_cpu({"load": 11.0, "temp": None, "fan": None, "power": None,
                       "sensors_ready": True})
    assert page._live_temp is None
    assert page._live_fan is None
    assert page._live_power is None


def test_cpu_subtitle_labels_non_standard_sensor(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_cpu({"load": 10.0, "temp": 61.0, "temp_source": "Core (Tctl/Tdie)",
                       "sensors_ready": True})
    subtitle = page._metric_cards["cpu"].subtitle_label.text()
    assert "Core (Tctl/Tdie)" in subtitle     # 如实标注来源


def test_gpu_card_reports_missing_gpu(qapp):
    """开了传感器但这台机器没有显卡节点 → 「未检测到显卡」，不是永久占位。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_gpu({"sensors_ready": True, "gpu_name": None, "gpu_load": None})
    assert page._metric_cards["gpu"].subtitle_label.text() == "未检测到显卡"


def test_storage_card_reports_missing_sensors(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_storage({"sensors_ready": True, "storage_disks": []})
    assert page._metric_cards["storage"].subtitle_label.text() == "未检测到存储传感器"


def test_metric_fallback_shows_sensor_error(qapp):
    """采样线程报过错误时，卡片要写原因，不能永远「正在读取传感器…」。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_cpu_error("实时采样不可用：缺少 psutil")
    value, subtitle = page._metric_fallback("cpu", "正在等待采样")
    assert subtitle == "实时采样不可用：缺少 psutil"
    assert value == "—"


def test_storage_unmatched_disk_is_labelled(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_storage({"sensors_ready": True, "storage_disks": [
        {"name": "Other Disk", "used_space": 50.0, "temp": 35.0,
         "read": 1.0, "write": 2.0},
    ]})
    subtitle = page._metric_cards["storage"].subtitle_label.text()
    assert "非系统盘" in subtitle
