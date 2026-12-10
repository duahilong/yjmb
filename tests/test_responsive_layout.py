"""tests/test_responsive_layout.py - 总览页的响应式换行

背景：窗口变窄时，四张指标卡曾被挤到 208px，显卡卡的「11.0 GB」折成两行、
存储卡被裁到边缘，右侧面板文字也溢出。ResponsiveGrid 按可用宽度决定列数：
指标卡 4 列 → 3 列 → 2 列，左右面板 2 列 → 1 列（上下堆叠）。
"""
import pytest

from PySide6.QtWidgets import QApplication, QLabel

from gui.components import ResponsiveGrid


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
