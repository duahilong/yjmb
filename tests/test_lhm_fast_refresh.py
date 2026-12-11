"""tests/test_lhm_fast_refresh.py - 低开销刷新路径（骨架缓存 / 按硬件刷新）

0.8.0 引入的 ``refresh_values`` / ``refresh_values_for`` / ``refresh_hardware``
是实时监控每帧都要走的路，之前**完全没有测试**；而 docs 里写的是「字段与完整
dump 逐项一致（有测试校验）」。这里用假硬件对象把下面几件事钉住：

1. 快速路径只重读 ``Value``，其余字段与完整 dump 一致；
2. ``Accept``（``hw.Update()``）之后骨架缓存必须作废，否则 ``min`` / ``max``
   会永远停在第一次完整 dump 的值（0.9.2 修的 bug）；
3. 传感器数量不变但名字变了（顺序/重排）要能识别出来并退回完整 dump；
4. ``_target_age_s`` 对「从没 Accept 过的新硬件」必须强制刷新。
"""
import pytest

from utils.lhm.session import LhmSession


class FakeSensor:
    def __init__(self, name, value, index=0, minimum=None, maximum=None):
        self.Name = name
        self.Value = value
        self.Min = minimum
        self.Max = maximum
        self.Index = index
        self.SensorType = "Temperature"
        self.Identifier = f"/fake/{name}"
        self.Control = None


class FakeHardware:
    def __init__(self, identifier, name="Fake CPU", htype="Cpu", sensors=None):
        self.Identifier = identifier
        self.Name = name
        self.HardwareType = htype
        self._sensors = list(sensors or [])
        self.SubHardware = []
        self.update_calls = 0

    @property
    def Sensors(self):
        return list(self._sensors)

    def Update(self):
        """模拟 Accept：值与 min/max 都会变（驱动重新采样）。"""
        self.update_calls += 1
        for sensor in self._sensors:
            sensor.Value = (sensor.Value or 0.0) + 10.0
            sensor.Min = (sensor.Min or 0.0) + 1.0
            sensor.Max = (sensor.Max or 0.0) + 20.0


def _session_with(hardware):
    session = LhmSession.__new__(LhmSession)  # 不走 _open()，避免依赖真实 LHM
    session._computer = _FakeComputer([hardware])
    session._sensor_groups = ("cpu",)
    session._updated_at = {}
    session._sensor_meta = {}
    session.available = True
    session.error = ""
    session.is_admin = True
    session.open_ms = 0.0
    session.sensors_enabled = True
    return session


class _FakeComputer:
    def __init__(self, hardware):
        self.Hardware = list(hardware)


def _sensors_by_name(node):
    return {item["name"]: item for item in node["sensors"]}


def test_fast_dump_keeps_static_fields_and_refreshes_value():
    hw = FakeHardware("/intelcpu/0", sensors=[FakeSensor("CPU Package", 40.0, minimum=30.0, maximum=50.0)])
    session = _session_with(hw)

    full = session._dump_fast(hw, 0)          # 首次：走完整 dump 建骨架
    hw._sensors[0].Value = 55.0                # 只有 Value 变了（缓存值被别处刷新）
    fast = session._dump_fast(hw, 0)

    full_sensor = _sensors_by_name(full)["CPU Package"]
    fast_sensor = _sensors_by_name(fast)["CPU Package"]
    assert fast_sensor["value"] == 55.0
    assert fast_sensor["name"] == full_sensor["name"]
    assert fast_sensor["type"] == full_sensor["type"]
    assert fast_sensor["identifier"] == full_sensor["identifier"]
    assert fast_sensor["index"] == full_sensor["index"]
    assert hw.Sensors[0].Min == 30.0  # 传感器自身没被 Update，min/max 不该变


def test_accept_invalidates_skeleton_so_min_max_do_not_go_stale():
    """真 bug：Accept 之后 min/max 必须更新，不能停在第一次完整 dump 的值。"""
    hw = FakeHardware("/intelcpu/0", sensors=[FakeSensor("CPU Package", 40.0, minimum=30.0, maximum=50.0)])
    session = _session_with(hw)

    session._dump_fast(hw, 0)                 # 建骨架（min=30 / max=50）
    session.refresh_hardware(lambda name, htype, ident: True)  # Accept

    node = session._dump_fast(hw, 0)
    sensor = _sensors_by_name(node)["CPU Package"]
    assert hw.update_calls == 1
    assert sensor["value"] == 50.0             # 40 + 10
    assert sensor["min"] == 31.0               # 30 + 1 —— 旧实现会停在 30.0
    assert sensor["max"] == 70.0               # 50 + 20 —— 旧实现会停在 50.0


def test_fast_dump_falls_back_when_sensor_names_change():
    """数量不变但名字变了：不能把 A 的值安到 B 的名字上。"""
    hw = FakeHardware("/intelcpu/0", sensors=[FakeSensor("CPU Package", 40.0), FakeSensor("CPU Core #1", 41.0)])
    session = _session_with(hw)
    session._dump_fast(hw, 0)

    hw._sensors = [FakeSensor("CPU Package", 42.0), FakeSensor("CPU Core #2", 43.0)]
    node = session._dump_fast(hw, 0)

    sensors = _sensors_by_name(node)
    assert set(sensors) == {"CPU Package", "CPU Core #2"}
    assert sensors["CPU Core #2"]["value"] == 43.0


def test_fast_dump_falls_back_when_sensor_count_changes():
    hw = FakeHardware("/intelcpu/0", sensors=[FakeSensor("CPU Package", 40.0)])
    session = _session_with(hw)
    session._dump_fast(hw, 0)

    hw._sensors.append(FakeSensor("CPU Core #1", 41.0))
    node = session._dump_fast(hw, 0)
    assert len(node["sensors"]) == 2


def test_target_age_forces_refresh_for_never_accepted_hardware():
    """热插拔进来的新硬件没有时间戳 → 必须先 Accept，否则一直读没采过的值。"""
    hw = FakeHardware("/intelcpu/0", sensors=[FakeSensor("CPU Package", 40.0)])
    session = _session_with(hw)
    session._updated_at = {"/motherboard": 0.0}  # 别的时间戳很新

    age = session._target_age_s({"cpu"}, lambda name, htype, ident: htype == "Cpu")
    assert age >= 1e8

    session.refresh_hardware(lambda name, htype, ident: True)
    assert "/intelcpu/0" in session._updated_at
    assert session._target_age_s({"cpu"}, lambda name, htype, ident: htype == "Cpu") < 1e8


def test_target_age_zero_when_nothing_matches():
    """该类别没开 / 没有这类硬件：这一帧不必 Accept。"""
    hw = FakeHardware("/motherboard", htype="Motherboard", sensors=[])
    session = _session_with(hw)
    session._updated_at = {"/motherboard": 0.0}

    age = session._target_age_s({"gpu"}, lambda name, htype, ident: htype == "Gpu")
    assert age == 0.0


def test_selected_hardware_updates_its_sub_hardware():
    """选中父节点时必须连子硬件一起 Update（主板 → SuperIO 的风扇/温度）。

    LHM 的 ``hw.Update()`` 不保证递归更新子硬件；只更新父节点的话风扇转速
    一直是旧值，fan_pick 的波动判定永远得不出结论（0.9.3 修的 bug）。
    """
    sub = FakeHardware("/motherboard/superio", name="SuperIO", htype="SuperIO",
                       sensors=[FakeSensor("Fan #2", 1200.0)])
    board = FakeHardware("/motherboard", name="Board", htype="Motherboard", sensors=[])
    board.SubHardware = [sub]
    session = _session_with(board)

    session.refresh_hardware(lambda name, htype, ident: ident == "/motherboard")

    assert board.update_calls == 1
    assert sub.update_calls == 1                      # 旧实现只更新父节点
    assert "/motherboard/superio" in session._updated_at
