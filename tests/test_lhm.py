"""
tests/test_lhm.py - LHM 接入层测试

覆盖三件事：
1. 单位换算规则（踩过的坑：功率混在 Load 里、Data 尺度不一）；
2. 加载失败时的降级行为（不能把异常抛给调用方）；
3. 快照查询接口的语义（NaN/null 一律视为读不到）。
"""
import math
import os

import pytest

from utils.lhm import loader, units
from utils.lhm.session import LhmSession, LhmSnapshot, _number, _text
from utils.lhm.sensor_types import (
    category_for_hardware,
    default_unit,
    sensor_label,
)


# ---------------------------------------------------------------- 单位换算


def test_power_mislabeled_as_load_becomes_watts():
    """NVIDIA 的 GPU Power 是 Load 类型，实际单位是 W。"""
    unit, value = units.normalize("gpu", "Load", "GPU Power", 26.895, "%")
    assert unit == "W"
    assert value == 26.895


def test_board_power_also_watts():
    unit, value = units.normalize("gpu", "Load", "GPU Board Power", 34.461, "%")
    assert unit == "W"


def test_gpu_smalldata_is_megabytes():
    """NVIDIA 显存是 MB 数值，转成字节。"""
    unit, value = units.normalize("gpu", "SmallData", "GPU Memory Total", 11264.0, "B")
    assert unit == "B"
    assert value == 11264 * 1024 ** 2


def test_memory_data_is_gigabytes():
    """内存节点的 Memory Used 是 GB 数值，转成字节。"""
    unit, value = units.normalize("memory", "Data", "Memory Used", 17.0, "B")
    assert unit == "B"
    assert value == pytest.approx(17.0 * 1024 ** 3)


def test_storage_space_is_gigabytes():
    unit, value = units.normalize("storage", "Data", "Total Space", 1000.0, "B")
    assert value == pytest.approx(1000.0 * 1024 ** 3)


def test_unknown_sensor_is_left_untouched():
    """没命中规则时原样返回，不猜尺度。"""
    unit, value = units.normalize("cpu", "Load", "CPU Total", 12.5, "%")
    assert (unit, value) == ("%", 12.5)


def test_none_value_passes_through():
    assert units.normalize("gpu", "Load", "GPU Power", None, "%") == ("%", None)


def test_to_gb_and_to_mb():
    assert units.to_gb(1024 ** 3) == 1.0
    assert units.to_mb(1024 ** 2) == 1
    assert units.to_gb(None) is None


# ---------------------------------------------------------------- 归一化


def test_nan_and_none_become_none():
    """LHM 用 null 和 NaN 都表示读不到，必须统一成 None。"""
    assert _number(None) is None
    assert _number(float("nan")) is None
    assert _number(float("inf")) is None
    assert _number(3.14159) == 3.142


def test_text_strips_nul_padding():
    """本机 GXF-512 PRO 的型号带 NUL 填充。"""
    assert _text("GXF-512 PRO" + "\x00" * 20) == "GXF-512 PRO"
    assert _text("   ") is None
    assert _text(None) is None


# ---------------------------------------------------------------- 类型映射


def test_category_mapping():
    assert category_for_hardware("Cpu") == "cpu"
    assert category_for_hardware("SuperIO") == "motherboard"
    assert category_for_hardware("GpuNvidia") == "gpu"
    assert category_for_hardware("Storage") == "storage"
    assert category_for_hardware("Battery") is None
    assert category_for_hardware("NotARealType") is None


def test_sensor_labels_and_units():
    assert sensor_label("Temperature") == "温度"
    assert sensor_label("UnknownType") == "UnknownType"
    assert default_unit("Fan") == "RPM"
    assert default_unit("UnknownType") == ""


# ---------------------------------------------------------------- 加载降级


def test_missing_dlls_reports_cleanly(tmp_path):
    """目录不存在时返回不可用，不抛异常。"""
    runtime = loader._load(str(tmp_path / "nope"))
    assert runtime.available is False
    assert "缺少托管 DLL" in runtime.error


def test_partial_dll_dir_lists_missing(tmp_path):
    (tmp_path / "LibreHardwareMonitorLib.dll").write_bytes(b"")
    runtime = loader._load(str(tmp_path))
    assert runtime.available is False
    assert "BlackSharp.Core.dll" in runtime.error


def test_default_dll_dir_env_override(monkeypatch, tmp_path):
    monkeypatch.setenv("HWINFO_LHM_DIR", str(tmp_path))
    assert loader.default_dll_dir() == str(tmp_path)


def test_default_dll_dir_points_at_runtimes(monkeypatch):
    monkeypatch.delenv("HWINFO_LHM_DIR", raising=False)
    path = loader.default_dll_dir()
    assert path.endswith(os.path.join("lhm", "runtimes"))


def test_session_without_runtime_is_unavailable(monkeypatch, tmp_path):
    """加载失败时 session 仍然可构造，只是不可用。"""
    loader.reset_runtime()
    monkeypatch.setenv("HWINFO_LHM_DIR", str(tmp_path / "missing"))
    try:
        session = LhmSession(categories=("cpu",))
        assert session.available is False
        assert session.error
        snapshot = session.refresh()
        assert snapshot.available is False
        assert session.read_smbios() == {}
        session.close()  # 重复 close 不应报错
    finally:
        loader.reset_runtime()


# ---------------------------------------------------------------- 快照查询


def _snapshot():
    return LhmSnapshot(
        True,
        "",
        False,
        hardware=[
            {
                "name": "CPU",
                "type": "Cpu",
                "category": "cpu",
                "sensors": [
                    {"type": "Temperature", "name": "CPU Package", "value": None},
                    {"type": "Temperature", "name": "Core Max", "value": 45.0},
                    {"type": "Load", "name": "CPU Total", "value": 12.5},
                ],
                "sub_hardware": [],
            },
            {
                "name": "Board",
                "type": "Motherboard",
                "category": "motherboard",
                "sensors": [],
                "sub_hardware": [
                    {
                        "name": "Nuvoton",
                        "type": "SuperIO",
                        "category": "motherboard",
                        "sensors": [
                            {"type": "Fan", "name": "CPU Fan", "value": 1200.0},
                        ],
                        "sub_hardware": [],
                    }
                ],
            },
        ],
    )


def test_nodes_include_sub_hardware():
    snapshot = _snapshot()
    assert [n["name"] for n in snapshot.nodes("motherboard")] == ["Board", "Nuvoton"]
    assert len(snapshot.nodes()) == 3


def test_sensors_filters_by_type():
    snapshot = _snapshot()
    temps = snapshot.sensors("cpu", "Temperature")
    assert len(temps) == 2
    assert snapshot.sensors("memory") == []


def test_first_value_skips_unreadable_sensors():
    """CPU Package 是 None，必须跳过而不是返回 None 当作结果。"""
    snapshot = _snapshot()
    assert snapshot.first_value("cpu", "Temperature") == 45.0
    assert snapshot.first_value("cpu", "Temperature", "Core Max") == 45.0
    assert snapshot.first_value("cpu", "Temperature", "CPU Package") is None


def test_snapshot_counts():
    snapshot = _snapshot()
    assert snapshot.sensor_count() == 4
    assert snapshot.valued_count() == 3


def test_unavailable_snapshot_repr():
    assert "unavailable" in repr(LhmSnapshot(False, "boom"))


# ---------------------------------------------------------------- clr_loader 黑框补丁


def test_clr_loader_probe_is_patched():
    """回归：clr_loader 用 check_output 跑 ``dotnet --list-runtimes`` 且不带
    CREATE_NO_WINDOW，在无控制台的 GUI 进程里会弹出真正的控制台窗口
    （实测单次出现 2 个可见窗口）。必须替换成走 subprocess_safe 的版本。
    """
    pytest.importorskip("clr_loader")
    from clr_loader.util import find as clr_find

    loader.reset_runtime()
    loader._patch_clr_loader_dotnet_probe()
    assert getattr(clr_find, "_hwinfo_no_window_patched", False) is True


def test_patched_probe_uses_safe_subprocess(monkeypatch):
    """替换后的探测函数必须经 utils.subprocess_safe，不能自己调 subprocess。"""
    pytest.importorskip("clr_loader")
    from clr_loader.util import find as clr_find

    loader._patch_clr_loader_dotnet_probe()

    calls = []

    def fake_run(cmd, timeout=10, **kwargs):
        calls.append((cmd, timeout))

        class R:
            returncode = 0
            stdout = ""  # 无运行时也算合法输出，函数应返回空迭代器
            stderr = ""

        return R()

    monkeypatch.setattr("utils.subprocess_safe.run", fake_run)
    specs = list(clr_find.find_runtimes_using_cli("dotnet"))
    assert specs == []
    assert calls, "应当通过安全封装调用 dotnet"
    assert calls[0][0][0] == "dotnet"
    assert "--list-runtimes" in calls[0][0]


def test_patch_is_idempotent():
    pytest.importorskip("clr_loader")
    loader._patch_clr_loader_dotnet_probe()
    first = __import__("clr_loader.util.find", fromlist=["find"]).find_runtimes_using_cli
    loader._patch_clr_loader_dotnet_probe()
    second = __import__("clr_loader.util.find", fromlist=["find"]).find_runtimes_using_cli
    assert first is second


# ---------------------------------------------------------------- 真实会话
# 只在机器上和 DLL 都齐备时跑；否则跳过，不让 CI 因环境失败。

def _lhm_ready() -> bool:
    loader.reset_runtime()
    return loader.get_runtime().available


@pytest.mark.skipif(not _lhm_ready(), reason="当前环境没有可用的 LHM 运行时")
def test_live_session_lifecycle():
    """真实打开 → 刷新 → 读 SMBIOS → 关闭，验证资源成对释放。"""
    with LhmSession(categories=("cpu", "gpu"), enable_sensors=True) as session:
        assert session.available is True
        assert session.error == ""

        snapshot = session.refresh()
        assert snapshot.available is True
        assert snapshot.sensor_count() > 0
        # 非管理员下 CPU 温度读不到，但 GPU 与负载一定有值
        assert snapshot.valued_count() > 0

        smbios = session.read_smbios()
        assert "board" in smbios and "bios" in smbios

    assert session.available is False


@pytest.mark.skipif(not _lhm_ready(), reason="当前环境没有可用的 LHM 运行时")
def test_live_smbios_only_session_is_cheap():
    """不启用传感器时不刷新硬件树，只读 SMBIOS。"""
    with LhmSession(enable_sensors=False) as session:
        assert session.available is True
        assert session.sensors_enabled is False

        snapshot = session.refresh()
        assert snapshot.available is True
        assert snapshot.sensor_count() == 0

        # SMBIOS 仍然可读——这是 CPU 字段的来源
        smbios = session.read_smbios()
        assert "board" in smbios



@pytest.mark.skipif(not _lhm_ready(), reason="当前环境没有可用的 LHM 运行时")
def test_live_snapshot_values_are_finite():
    """快照里不能出现 NaN/Inf，全部归一化为 None 或有限浮点。"""
    with LhmSession(categories=("cpu",), enable_sensors=True) as session:
        snapshot = session.refresh()
        for node in snapshot.nodes():
            for sensor in node["sensors"]:
                value = sensor["value"]
                if value is not None:
                    assert math.isfinite(value)


@pytest.mark.skipif(not _lhm_ready(), reason="当前环境没有可用的 LHM 运行时")
def test_live_unknown_category_is_empty():
    """未开启的硬件组不应返回节点。"""
    with LhmSession(categories=("cpu",), enable_sensors=True) as session:
        snapshot = session.refresh()
        assert snapshot.nodes("storage") == []


@pytest.mark.skipif(not _lhm_ready(), reason="当前环境没有可用的 LHM 运行时")
def test_repeated_sessions_do_not_break_visitor_registration():
    """回归：每次新建 Visitor 类会让 pythonnet 抛
    ``Duplicate type name within an assembly``，导致之后所有 Computer
    构造失败。Visitor 必须全局只注册一次。"""
    from utils.lhm import session as session_mod

    first = session_mod._get_visitor(loader.get_runtime())
    second = session_mod._get_visitor(loader.get_runtime())
    assert first is second

    for _ in range(3):
        with LhmSession(categories=("cpu",), enable_sensors=True) as session:
            assert session.available is True, session.error

