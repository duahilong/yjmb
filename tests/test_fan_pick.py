"""tests/test_fan_pick.py - CPU 风扇判定

LHM 只按 SuperIO 通道号命名风扇（``Fan #1`` … ``Fan #N``），名字里没有
"这路接的是 CPU 还是机箱"，所以这里测的是**判定逻辑**：

1. 配置覆盖（fan_mapping）优先级最高，主板不符就忽略；
2. 只有一路在转 → 直接采纳；
3. 多路在转 → 用转速变异系数（stdev/mean）找随 CPU 调速的那一路；
   分差不够大就不下结论（宁可不显示，也不能标错）；
4. 全 0 / 无快照 → 不判定；
5. 展示层：未接的风扇位不出现在主板页。

实测依据（i3-10100 + B460，8 线程满载 25 秒）：
``Fan #2`` CV=0.0132（CPU 散热器），``Fan #3`` CV=0.0018（机箱），差 7 倍。
"""
import pytest

from utils.lhm.fan_pick import (
    CONFIDENCE_NONE,
    CONFIDENCE_NAME,
    CONFIDENCE_ONLY_ONE,
    CONFIDENCE_PROFILE,
    CONFIDENCE_VARIANCE,
    FanPicker,
    fan_rows,
    fans_from_snapshot,
    temperature_rows,
)


class FakeSnapshot:
    def __init__(self, nodes, available=True):
        self._nodes = nodes
        self.available = available

    def nodes(self, category=None):
        return list(self._nodes)

    def sensors(self, category, sensor_type=None):
        found = []
        for node in self._nodes:
            for sensor in node.get("sensors") or ():
                if sensor_type is None or sensor["type"] == sensor_type:
                    found.append(sensor)
        return found


def _board(name, fans, controls=None, temps=()):
    controls = controls or {}
    sensors = []
    for fan_name, rpm in fans.items():
        sensors.append({"type": "Fan", "name": fan_name, "value": rpm, "unit": "RPM"})
        if fan_name in controls:
            sensors.append(
                {"type": "Control", "name": fan_name, "value": controls[fan_name], "unit": "%"}
            )
    for temp_name, value in temps:
        sensors.append({"type": "Temperature", "name": temp_name, "value": value, "unit": "°C"})
    return {"name": name, "type": "SuperIO", "category": "motherboard", "sensors": sensors,
            "sub_hardware": []}


def _snapshot(**fans):
    return FakeSnapshot([_board("ITE IT8613E", fans)])


def _snapshot_on(board_name, **fans):
    return FakeSnapshot([_board(board_name, fans)])


# ---------------------------------------------------------------- 采集层


def test_fans_from_snapshot_pairs_control_by_name():
    snapshot = FakeSnapshot([_board(
        "ITE IT8613E",
        {"Fan #1": 0.0, "Fan #2": 1267.0},
        controls={"Fan #1": 100.0, "Fan #2": 60.0},
    )])
    fans = fans_from_snapshot(snapshot)
    assert [f["name"] for f in fans] == ["Fan #1", "Fan #2"]
    assert fans[1]["rpm"] == 1267.0
    assert fans[1]["control"] == 60.0


def test_fans_from_snapshot_handles_unavailable():
    assert fans_from_snapshot(None) == []
    assert fans_from_snapshot(FakeSnapshot([], available=False)) == []


# ---------------------------------------------------------------- 判定：无数据


def test_no_spinning_fan_means_no_decision():
    picker = FanPicker()
    picker.observe(_snapshot(**{"Fan #1": 0.0, "Fan #2": 0.0}))
    decision = picker.decide()
    assert decision["confidence"] == CONFIDENCE_NONE
    assert decision["name"] is None and decision["rpm"] is None


def test_no_snapshot_means_no_decision():
    assert FanPicker().decide()["confidence"] == CONFIDENCE_NONE


# ---------------------------------------------------------------- 判定：单路


def test_only_one_spinning_fan_is_used():
    picker = FanPicker()
    picker.observe(_snapshot(**{"Fan #1": 0.0, "Fan #2": 1180.0, "Fan #3": 0.0}))
    decision = picker.decide()
    assert decision["confidence"] == CONFIDENCE_ONLY_ONE
    assert decision["name"] == "Fan #2"
    assert decision["rpm"] == 1180.0


# ---------------------------------------------------------------- 判定：波动


def _feed(picker, cpu_values, case_values, board_name="ITE IT8613E"):
    for cpu, case in zip(cpu_values, case_values):
        picker.observe(_snapshot_on(board_name, **{"Fan #2": cpu, "Fan #3": case}))


def test_variance_picks_the_fan_that_follows_cpu():
    """实测数据形态：CPU 风扇波动 4 倍于机箱风扇。"""
    picker = FanPicker()
    _feed(
        picker,
        [1245.4, 1257.0, 1264.0, 1257.0, 1280.8, 1261.7, 1252.3, 1300.6],
        [1180.1, 1182.1, 1180.1, 1182.1, 1178.0, 1178.0, 1178.0, 1182.1],
    )
    decision = picker.decide()
    assert decision["confidence"] == CONFIDENCE_VARIANCE
    assert decision["name"] == "Fan #2"


def test_variance_needs_enough_samples():
    picker = FanPicker()
    _feed(picker, [1200.0, 1300.0], [1180.0, 1181.0])
    assert picker.decide()["confidence"] == CONFIDENCE_NONE


def test_variance_refuses_when_fans_are_indistinguishable():
    """两路波动差不多时不下结论——宁可 CPU 卡片不显示风扇。"""
    picker = FanPicker()
    _feed(
        picker,
        [1200.0, 1215.0, 1185.0, 1210.0, 1190.0, 1205.0, 1195.0, 1210.0],
        [1100.0, 1114.0, 1086.0, 1109.0, 1091.0, 1104.0, 1096.0, 1109.0],
    )
    assert picker.decide()["confidence"] == CONFIDENCE_NONE


def test_variance_refuses_when_rpm_never_moves():
    picker = FanPicker()
    _feed(picker, [1200.0] * 8, [1180.0] * 8)
    assert picker.decide()["confidence"] == CONFIDENCE_NONE


# ---------------------------------------------------------------- 判定：配置覆盖


def test_profile_mapping_wins_over_variance():
    picker = FanPicker(mapping={"board": "H510M LIGHTXY", "cpu": "Fan #3"})
    _feed(
        picker,
        [1245.4, 1257.0, 1264.0, 1257.0, 1280.8, 1261.7, 1252.3, 1300.6],
        [1180.1, 1182.1, 1180.1, 1182.1, 1178.0, 1178.0, 1178.0, 1182.1],
        board_name="H510M LIGHTXY",
    )
    decision = picker.decide()
    assert decision["confidence"] == CONFIDENCE_PROFILE
    assert decision["name"] == "Fan #3"


def test_profile_mapping_is_ignored_on_another_board():
    picker = FanPicker(mapping={"board": "Z790MPOWER", "cpu": "Fan #3"})
    _feed(
        picker,
        [1245.4, 1257.0, 1264.0, 1257.0, 1280.8, 1261.7, 1252.3, 1300.6],
        [1180.1, 1182.1, 1180.1, 1182.1, 1178.0, 1178.0, 1178.0, 1182.1],
    )
    # 主板不符 → 回落到波动判定，选中真正随 CPU 变化的 Fan #2
    assert picker.decide()["name"] == "Fan #2"


def test_profile_mapping_pointing_at_stopped_fan_is_ignored():
    picker = FanPicker(mapping={"cpu": "Fan #1"})
    picker.observe(_snapshot(**{"Fan #1": 0.0, "Fan #2": 1200.0}))
    decision = picker.decide()
    assert decision["name"] == "Fan #2"
    assert decision["confidence"] == CONFIDENCE_ONLY_ONE


# ---------------------------------------------------------------- 判定：固件命名


def test_firmware_cpu_fan_name_wins_over_variance():
    """固件自己叫「CPU Fan」的那一路直接采纳（0.9.3），比波动判据更硬。"""
    picker = FanPicker()
    for _ in range(8):
        picker.observe(FakeSnapshot([_board(
            "Nuvoton NCT6798",
            {"CPU Fan": 1200.0, "Fan #2": 1245.0, "Fan #3": 1180.0},
        )]))
    decision = picker.decide()
    assert decision["confidence"] == CONFIDENCE_NAME
    assert decision["name"] == "CPU Fan"


def test_ambiguous_cpu_names_do_not_decide():
    """两路都带 CPU（CPU Fan / CPU Fan 2）时不下结论，交给后面的判据。"""
    picker = FanPicker()
    picker.observe(FakeSnapshot([_board(
        "Nuvoton NCT6798",
        {"CPU Fan": 1200.0, "CPU Fan 2": 1180.0},
    )]))
    decision = picker.decide()
    assert decision["confidence"] == CONFIDENCE_NONE


def test_profile_mapping_wins_over_firmware_name():
    picker = FanPicker(mapping={"cpu": "Fan #2"})
    picker.observe(FakeSnapshot([_board(
        "Nuvoton NCT6798",
        {"CPU Fan": 1200.0, "Fan #2": 1180.0},
    )]))
    decision = picker.decide()
    assert decision["confidence"] == CONFIDENCE_PROFILE
    assert decision["name"] == "Fan #2"


def test_reset_clears_history():
    picker = FanPicker()
    picker.observe(_snapshot(**{"Fan #2": 1200.0}))
    assert picker.history("Fan #2") == [1200.0]
    picker.reset()
    assert picker.history("Fan #2") == []
    assert picker.decide()["confidence"] == CONFIDENCE_NONE


# ---------------------------------------------------------------- 展示层


def test_fan_rows_skip_unpopulated_channels():
    rows = fan_rows([
        {"name": "Fan #1", "rpm": 0.0, "control": 100.0},   # PWM 在但不转：保留
        {"name": "Fan #2", "rpm": 1267.0, "control": 60.0},
        {"name": "Fan #4", "rpm": 0.0, "control": None},    # 空槽位：隐藏
    ])
    assert rows == [
        ("风扇 #1", "0 RPM · PWM 100%"),
        ("风扇 #2", "1267 RPM · PWM 60%"),
    ]


def test_fan_rows_handles_missing_control():
    assert fan_rows([{"name": "Fan #2", "rpm": 900.0, "control": None}]) == [
        ("风扇 #2", "900 RPM")
    ]


def test_temperature_rows_formats_celsius():
    snapshot = FakeSnapshot([_board("ITE IT8613E", {}, temps=[("Temperature #3", 44.0)])])
    assert temperature_rows(snapshot) == [("温度 #3", "44 °C")]


def test_temperature_rows_skips_empty_values():
    snapshot = FakeSnapshot([_board("ITE IT8613E", {}, temps=[("Temperature #1", None)])])
    assert temperature_rows(snapshot) == []


# ---------------------------------------------------------------- 接入层


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def test_overview_stores_fan_rows_and_keeps_fan_out_when_unknown(qapp):
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_cpu({
        "load": 40.0, "temp": 55.0, "fan": None, "fan_name": None,
        "fan_confidence": CONFIDENCE_NONE, "power": 30.0,
        "fans": [{"name": "Fan #2", "rpm": 1200.0, "control": 50.0}],
        "board_rows": [("风扇 #2", "1200 RPM · PWM 50%")],
    })
    subtitle = page._cpu_live_subtitle(40.0)
    assert "RPM" not in subtitle          # 判不出来就不显示风扇
    assert page.live_board_rows() == [("风扇 #2", "1200 RPM · PWM 50%")]
