"""tests/test_live_cpu.py - 总览页 CPU 实时卡片

覆盖：
1. Sparkline 的取值裁剪与空数据（不能因为脏数据画出越界曲线）
2. 卡片副标题在"有温度/风扇""无传感器""无权限"三种情况下都给出明确文案
3. 后台采样线程的信号契约（payload 字段齐全，缺失项是 None 而不是 0）
"""
import pytest

from PySide6.QtWidgets import QApplication

from gui.components import Sparkline, MetricCard


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


# ---------------------------------------------------------------- Sparkline


def test_sparkline_clamps_out_of_range_values(qapp):
    spark = Sparkline()
    spark.set_values([-10, 0, 50, 100, 250])
    assert spark._values == [0.0, 0.0, 50.0, 100.0, 100.0]


def test_sparkline_keeps_only_latest_points(qapp):
    spark = Sparkline(points=5)
    for value in range(1, 10):
        spark.append(value)
    assert spark._values == [5.0, 6.0, 7.0, 8.0, 9.0]


def test_sparkline_handles_empty_and_single(qapp):
    """空或单点不应崩溃（paintEvent 会提前返回）。"""
    spark = Sparkline(points=10)
    spark.set_values([])
    assert spark._values == []
    spark.set_values([42])
    assert spark._values == [42.0]
    spark.grab()  # 触发绘制，不应抛异常


def test_sparkline_paints_without_error(qapp):
    spark = Sparkline()
    spark.set_values([10, 30, 60, 90, 40])
    spark.resize(200, 40)
    spark.grab()


# ---------------------------------------------------------------- MetricCard


def test_metric_card_chart_mode_has_no_progress_bar(qapp):
    card = MetricCard("cpu", "处理器", "25%", "温度 46 °C", chart=True)
    assert card.chart is not None
    assert card.progress is None


def test_metric_card_set_data_updates_chart(qapp):
    card = MetricCard("cpu", "处理器", "—", "", chart=True)
    card.set_data("42%", "温度 46 °C · 风扇 1327 RPM", history=[10, 20, 42])
    assert card.value_label.text() == "42%"
    assert "1327" in card.subtitle_label.text()
    assert card.chart._values == [10.0, 20.0, 42.0]


def test_metric_card_meta_in_header_reclaims_space_for_chart(qapp):
    """温度/风扇/功耗移到右上角后，曲线要占满剩余高度。"""
    from PySide6.QtCore import Qt

    plain = MetricCard("cpu", "处理器", "25%", "温度 46 °C", chart=True)
    compact = MetricCard("cpu", "处理器", "25%", "温度 46 °C",
                         chart=True, meta_in_header=True)

    assert plain._meta_in_header is False
    assert compact._meta_in_header is True

    # 主布局里不再有独立的副标题行
    def has_subtitle_row(card):
        layout = card.layout()
        return any(
            layout.itemAt(index).widget() is card.subtitle_label
            for index in range(layout.count())
        )

    assert has_subtitle_row(plain) is True
    assert has_subtitle_row(compact) is False

    # 副标题贴右侧
    assert compact.subtitle_label.alignment() & Qt.AlignmentFlag.AlignRight

    # 曲线拿到弹性高度
    assert compact.chart.sizePolicy().verticalPolicy().name == "Expanding"
    # 标题行可能折成两行，曲线最小高度相应下调（仍可读）
    assert compact.chart.minimumHeight() >= 38


def test_metric_card_meta_in_header_still_shows_text(qapp):
    card = MetricCard("cpu", "处理器", "—", "", chart=True, meta_in_header=True)
    card.set_data("30%", "温度 48 °C · 风扇 1200 RPM · 40 W")
    assert "48" in card.subtitle_label.text()
    assert "1200" in card.subtitle_label.text()


# ---------------------------------------------------------------- 卡片文案


def test_cpu_subtitle_includes_temp_fan_power():
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._live_temp = 46.0
    page._live_fan = 1327.0
    page._live_power = 38.5
    subtitle = page._cpu_live_subtitle(25.0)
    assert "46" in subtitle and "°C" in subtitle
    assert "1327" in subtitle and "RPM" in subtitle
    assert "38" in subtitle and "W" in subtitle


def test_cpu_subtitle_without_sensors_explains_permission():
    """读不到传感器时必须说明原因，不能显示 0 温度。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._live_sensors_seen = True   # 已收到过读数，才谈"读不到"
    page._live_is_admin = False
    assert "管理员" in page._cpu_live_subtitle(10.0)

    page._live_sensor_error = "传感器不可用"
    assert page._cpu_live_subtitle(10.0) == "传感器不可用"


def test_cpu_subtitle_only_power_says_why_temp_missing():
    """对照机现象：只读到 0 W、没有温度/风扇 → 必须指出缺驱动，别只显示 0 W。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._live_sensors_seen = True
    page._live_power = 0.0
    page._live_temp = None
    page._live_is_admin = True
    page._live_sensor_hint = "温度需 PawnIO 驱动"
    assert "PawnIO" in page._cpu_live_subtitle(14.0)

    page._live_is_admin = False
    assert "管理员" in page._cpu_live_subtitle(14.0)


def test_cpu_subtitle_uses_generic_hint_when_driver_present():
    """驱动装了但温度仍读不到 → 不能再说缺驱动。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._live_sensors_seen = True
    page._live_power = 0.0
    page._live_is_admin = True
    page._live_sensor_hint = "温度传感器不可读"
    subtitle = page._cpu_live_subtitle(14.0)
    assert "PawnIO" not in subtitle
    assert "不可读" in subtitle


def test_on_live_cpu_updates_card_and_history():
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_cpu({"load": 33.3, "temp": 48, "fan": 1200, "power": 40})
    assert page._live_load == pytest.approx(33.3)
    assert page._live_temp == 48
    assert len(page._cpu_history) == 1
    assert page._metric_cards["cpu"].value_label.text() == "33%"


def test_on_live_cpu_ignores_missing_load():
    """load 为 None 时不能把卡片写成 'None%'。"""
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    page._on_live_cpu({"load": None, "temp": 46, "fan": 1200, "power": 40})
    assert page._live_load is None
    assert page._metric_cards["cpu"].value_label.text() == "—"


def test_live_history_is_bounded():
    from gui.pages.overview import OverviewPage

    page = OverviewPage()
    for index in range(120):
        page._on_live_cpu({"load": index % 100, "temp": None, "fan": None, "power": None})
    assert len(page._cpu_history) == 60
