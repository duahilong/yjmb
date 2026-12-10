"""
tests/test_lhm_gpu.py - GPU 从 LHM 取数与配对逻辑

重点：
1. LHM 的 GPU 节点与 WMI 条目只能靠名称/PCI 配对，按列表下标会串号；
2. 只认语义等价的传感器——Intel 核显没有 ``GPU Core`` 负载，不能拿
   ``D3D 3D`` 冒充整体负载；
3. LHM 缺失时由 pynvml 兜底，两者互不覆盖对方已填的值。
"""
from unittest.mock import MagicMock, patch

import pytest

from utils.lhm import gpu_info
from utils.lhm.session import LhmSnapshot


# ---------------------------------------------------------------- 归一化与 PCI


def test_normalize_name_strips_trademark_and_spaces():
    assert gpu_info.normalize_name("NVIDIA GeForce RTX 2080 Ti") == "nvidiageforcertx2080ti"
    assert gpu_info.normalize_name("Intel(R) UHD Graphics") == "inteluhdgraphics"
    assert gpu_info.normalize_name("AMD Radeon(TM) RX 6800") == "amdradeonrx6800"
    assert gpu_info.normalize_name("") == ""
    assert gpu_info.normalize_name(None) == ""


def test_pci_ids_from_pnp_device_id():
    assert gpu_info.pci_ids(r"PCI\VEN_10DE&DEV_1E07&SUBSYS_A0181B4C") == ("10DE", "1E07")
    assert gpu_info.pci_ids("\\?\\PCI#VEN_8086&DEV_A788&SUBSYS_7E011462") == ("8086", "A788")
    assert gpu_info.pci_ids("") is None
    assert gpu_info.pci_ids("/gpu-nvidia/0") is None


# ---------------------------------------------------------------- 取数


def _snapshot(nodes):
    return LhmSnapshot(True, "", False, hardware=nodes)


def _gpu_node(hw_type, name, identifier, sensors):
    return {
        "name": name,
        "type": hw_type,
        "category": "gpu",
        "identifier": identifier,
        "sensors": sensors,
        "sub_hardware": [],
    }


def _sensor(sensor_type, name, value):
    return {"type": sensor_type, "name": name, "value": value, "unit": ""}


def _nvidia_node(load=17.0, used=3714.0, total=11264.0):
    return _gpu_node(
        "GpuNvidia", "NVIDIA GeForce RTX 2080 Ti", "/gpu-nvidia/0",
        [
            _sensor("Load", "GPU Core", load),
            _sensor("SmallData", "GPU Memory Total", total),
            _sensor("SmallData", "GPU Memory Used", used),
            _sensor("Temperature", "GPU Core", 31.0),
        ],
    )


def _intel_node():
    """核显：没有 GPU Core 负载，也没有独立显存容量。"""
    return _gpu_node(
        "GpuIntel", "Intel(R) UHD Graphics",
        "/gpu-intel-integrated/%5C%5C%3F%5CPCI%23VEN_8086%26DEV_A788%26SUBSYS_7E011462",
        [
            _sensor("Clock", "GPU Core", 1650.0),
            _sensor("SmallData", "D3D Shared Memory Total", 32466.348),
            _sensor("Load", "D3D 3D", 0.0),
        ],
    )


def test_extract_stats_nvidia():
    stats = gpu_info.extract_stats(_snapshot([_nvidia_node()]))
    assert len(stats) == 1
    entry = stats[0]
    assert entry["vendor"] == "nvidia"
    assert entry["load_pct"] == 17.0
    assert entry["vram_total_mb"] == 11264
    assert entry["vram_used_mb"] == 3714


def test_extract_stats_intel_has_no_load_or_dedicated_vram():
    """核显不能把 D3D 引擎计数器当整体负载，也不能把共享内存当独立显存。"""
    stats = gpu_info.extract_stats(_snapshot([_intel_node()]))
    entry = stats[0]
    assert entry["vendor"] == "intel"
    assert entry["load_pct"] is None
    assert entry["vram_total_mb"] is None
    assert entry["vram_used_mb"] is None
    assert entry["pci"] == ("8086", "A788")


def test_extract_stats_ignores_null_sensors():
    node = _gpu_node("GpuNvidia", "GPU", "/gpu-nvidia/0", [
        _sensor("Load", "GPU Core", None),
        _sensor("SmallData", "GPU Memory Used", None),
    ])
    entry = gpu_info.extract_stats(_snapshot([node]))[0]
    assert entry["load_pct"] is None
    assert entry["vram_used_mb"] is None


def test_extract_stats_from_unavailable_snapshot():
    assert gpu_info.extract_stats(None) == []
    assert gpu_info.extract_stats(LhmSnapshot(False, "boom")) == []


# ---------------------------------------------------------------- 配对


def test_match_by_exact_normalized_name():
    stats = gpu_info.extract_stats(_snapshot([_nvidia_node(), _intel_node()]))
    hit = gpu_info.match(stats, "NVIDIA GeForce RTX 2080 Ti")
    assert hit["vendor"] == "nvidia"
    hit = gpu_info.match(stats, "Intel(R) UHD Graphics")
    assert hit["vendor"] == "intel"


def test_match_by_pci_when_name_differs():
    """WMI 与 LHM 名称不一致时用 PCI 标识兜底。"""
    stats = gpu_info.extract_stats(_snapshot([_intel_node()]))
    hit = gpu_info.match(
        stats, "Intel UHD 图形适配器",
        r"PCI\VEN_8086&DEV_A788&SUBSYS_7E011462",
    )
    assert hit is not None and hit["vendor"] == "intel"


def test_match_by_unique_vendor_candidate():
    stats = gpu_info.extract_stats(_snapshot([_intel_node()]))
    hit = gpu_info.match(stats, "未知显卡", None, "intel")
    assert hit is not None and hit["vendor"] == "intel"


def test_match_gives_up_on_ambiguous_vendor():
    """同厂商多个候选时必须放弃，不能随便挑一个（会串号）。"""
    twin_a = _gpu_node("GpuNvidia", "NVIDIA A", "/gpu-nvidia/0",
                       [_sensor("Load", "GPU Core", 1.0)])
    twin_b = _gpu_node("GpuNvidia", "NVIDIA B", "/gpu-nvidia/1",
                       [_sensor("Load", "GPU Core", 2.0)])
    stats = gpu_info.extract_stats(_snapshot([twin_a, twin_b]))
    assert gpu_info.match(stats, "未知显卡", None, "nvidia") is None


def test_match_returns_none_for_empty_stats():
    assert gpu_info.match([], "NVIDIA GeForce RTX 2080 Ti") is None


# ---------------------------------------------------------------- collector 集成


class TestCollectorEnrich:
    def setup_method(self):
        from collectors.gpu import GPUCollector

        self.collector = GPUCollector()

    def _gpu_list(self):
        return [{
            "类型": "独显",
            "名称": "NVIDIA GeForce RTX 2080 Ti",
            "厂商": "NVIDIA",
            "显存_MB": None,
            "负载_百分比": None,
            "显存使用_MB": None,
            "_pnp_device_id": r"PCI\VEN_10DE&DEV_1E07&SUBSYS_A0181B4C",
        }]

    @patch("utils.lhm.provider.is_active", return_value=True)
    @patch("utils.lhm.provider.snapshot")
    def test_lhm_fills_empty_fields(self, mock_snapshot, mock_active):
        mock_snapshot.return_value = _snapshot([_nvidia_node()])
        gpus = self._gpu_list()
        assert self.collector._enrich_from_lhm(gpus) is True
        assert gpus[0]["负载_百分比"] == 17.0
        assert gpus[0]["显存使用_MB"] == 3714
        assert gpus[0]["显存_MB"] == 11264

    @patch("utils.lhm.provider.is_active", return_value=True)
    @patch("utils.lhm.provider.snapshot")
    def test_lhm_does_not_override_existing_values(self, mock_snapshot, mock_active):
        mock_snapshot.return_value = _snapshot([_nvidia_node()])
        gpus = self._gpu_list()
        gpus[0]["负载_百分比"] = 99.0
        gpus[0]["显存使用_MB"] = 111
        gpus[0]["显存_MB"] = 8192
        self.collector._enrich_from_lhm(gpus)
        assert gpus[0]["负载_百分比"] == 99.0
        assert gpus[0]["显存使用_MB"] == 111
        assert gpus[0]["显存_MB"] == 8192

    @patch("utils.lhm.provider.is_active", return_value=False)
    def test_lhm_inactive_returns_false(self, mock_active):
        assert self.collector._enrich_from_lhm(self._gpu_list()) is False


class TestVramLooksWrong:
    def test_missing_or_nonpositive_is_wrong(self):
        from collectors.gpu import _vram_looks_wrong

        assert _vram_looks_wrong(None) is True
        assert _vram_looks_wrong(0) is True
        assert _vram_looks_wrong(-1048576) is True
        assert _vram_looks_wrong("bogus") is True

    def test_large_values_are_legitimate(self):
        """11 GB 卡就是 11264 MB，不能因为"大于 4GB"就判成溢出。

        AdapterRAM 的 uint32 饱和已由 _resolve_vram_mb 处理。
        """
        from collectors.gpu import _vram_looks_wrong

        assert _vram_looks_wrong(11264) is False
        assert _vram_looks_wrong(24576) is False
        assert _vram_looks_wrong(2048) is False


def test_gpu_collector_output_has_no_internal_keys():
    """_pnp_device_id 只用于配对，不能出现在输出里。"""
    from collectors.gpu import GPUCollector

    data = GPUCollector().collect()
    for item in data["显卡列表"]:
        assert not any(str(k).startswith("_") for k in item)
        assert "负载_百分比" in item
        assert "显存使用_MB" in item
