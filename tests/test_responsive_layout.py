"""tests/test_responsive_layout.py - 总览页的响应式换行

背景：窗口变窄时，四张指标卡曾被挤到 208px，显卡卡的「11.0 GB」折成两行、
存储卡被裁到边缘，右侧面板文字也溢出。ResponsiveGrid 按可用宽度决定列数：
指标卡 4 列 → 3 列 → 2 列，左右面板 2 列 → 1 列（上下堆叠）。
"""
import pytest

from PySide6.QtWidgets import QApplication, QLabel

from gui.components import MetricCard, ResponsiveGrid


@pytest.fixture(scope="module")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def _grid(items: int, min_item: int = 250, max_columns: int = 4) -> ResponsiveGrid:
    grid = ResponsiveGrid(min_item_width=min_item, max_columns=max_columns)
    grid.set_items([QLabel(f"item{index}") for index in range(items)])
    return grid


def test_column_count_follows_width(qapp):
    grid = _grid(4)
    cases = {
        400: 1,
        600: 2,
        900: 3,
        1300: 4,
        2400: 4,   # 上限不超过 max_columns
    }
    for width, expected in cases.items():
        grid.resize(width, 200)
        grid._relayout()
        assert grid.columns() == expected, f"width={width}"


def test_columns_never_exceed_item_count(qapp):
    grid = _grid(2, min_item=200, max_columns=4)
    grid.resize(2000, 200)
    grid._relayout()
    assert grid.columns() == 2


def test_grid_places_items_row_major(qapp):
    grid = _grid(4)
    grid.resize(600, 200)   # 2 列
    grid._relayout()
    layout = grid._grid
    positions = {}
    for index in range(layout.count()):
        widget = layout.itemAt(index).widget()
        row, column, _, _ = layout.getItemPosition(index)
        positions[widget.text()] = (row, column)
    assert grid.columns() == 2
    assert positions["item0"] == (0, 0)
    assert positions["item1"] == (0, 1)
    assert positions["item2"] == (1, 0)
    assert positions["item3"] == (1, 1)


def test_relayout_is_noop_when_columns_unchanged(qapp):
    """列数没变时不应重复 addWidget，否则会造成闪烁与布局膨胀。"""
    grid = _grid(4)
    grid.resize(1300, 200)
    grid._relayout()
    calls = []
    original = grid._grid.addWidget

    def spy(*args, **kwargs):
        calls.append(args)
        return original(*args, **kwargs)

    grid._grid.addWidget = spy
    grid.resize(1500, 200)   # 仍是 4 列
    grid._relayout()
    assert calls == []


def test_empty_grid_is_safe(qapp):
    grid = ResponsiveGrid(min_item_width=250)
    grid.set_items([])
    assert grid.columns() == 1
    assert grid.items() == []
    grid.resize(100, 100)
    grid._relayout()


def test_even_columns_skips_partial_rows(qapp):
    """4 张卡宁可 2×2，也不要 3+1 那种落单的排列。"""
    grid = _grid(4, min_item=230, max_columns=4)
    grid._even_columns = True

    # 能放下 3 列但放不下 4 列时，应退回 2 列
    grid.resize(760, 200)
    grid._relayout()
    assert grid.columns() == 2

    # 放得下 4 列就 4 列
    grid.resize(1200, 200)
    grid._relayout()
    assert grid.columns() == 4

    # 再窄就退回 1 列（连两列都放不下），同样不会出现残缺行
    grid.resize(400, 200)
    grid._relayout()
    assert grid.columns() == 1


def test_meta_wraps_instead_of_eliding(qapp):
    """空间不够时把参数折成两行，而不是画省略号。

    实测卡片 182px 高：标题 24 / 数值 46 / 曲线最小 46，标题行从 1 行撑到
    2 行（+16px）后曲线仍有约 52px，所以没有理由牺牲信息完整性。
    """
    card = MetricCard("cpu", "处理器", "25%", "46 °C · 1327 RPM · 38 W",
                      chart=True, meta_in_header=True)
    card.resize(233, 152)
    card.show()
    qapp.processEvents()

    assert card._meta_wrapped is True
    # 文字必须完整保留，不是省略后的「46 °C …」
    assert card.subtitle_label.text() == "46 °C · 1327 RPM · 38 W"
    assert card.subtitle_label.wordWrap() is True
    # 折行后曲线仍高于最小高度
    assert card.chart.height() >= card.chart.minimumHeight()


def test_meta_stays_on_one_line_when_wide(qapp):
    card = MetricCard("cpu", "处理器", "25%", "46 °C · 1327 RPM · 38 W",
                      chart=True, meta_in_header=True)
    card.resize(531, 152)
    card.show()
    qapp.processEvents()

    assert card._meta_wrapped is False
    assert card.subtitle_label.wordWrap() is False
    # 单行时曲线能拿回高度
    assert card.chart.height() > 60


def test_meta_wrap_reacts_to_resize(qapp):
    card = MetricCard("cpu", "处理器", "25%", "46 °C · 1327 RPM · 38 W",
                      chart=True, meta_in_header=True)
    card.show()

    card.resize(233, 152)
    qapp.processEvents()
    narrow_chart = card.chart.height()
    assert card._meta_wrapped is True

    card.resize(531, 152)
    qapp.processEvents()
    assert card._meta_wrapped is False
    assert card.chart.height() >= narrow_chart


def test_all_metric_cards_share_minimum_width(qapp):
    cards = [
        MetricCard("cpu", "处理器", "—", "温度 41 °C · 风扇 1318 RPM · 30 W",
                   chart=True, meta_in_header=True),
        MetricCard("memory", "内存", "—", "2 条 · 双通道", progress=0.5),
        MetricCard("gpu", "显卡", "—", "NVIDIA", ),
        MetricCard("storage", "存储", "—", "2 块磁盘"),
    ]
    widths = {card.minimumWidth() for card in cards}
    assert len(widths) == 1, f"最小宽度不一致: {widths}"
