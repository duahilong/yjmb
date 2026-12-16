"""
tests/test_detail_warnings.py - 详情页警告按类别过滤

背景：``CollectResult.warnings`` 是无类别的字符串列表，详情页以前把**所有类别**的
警告都显示出来（错误按模块过滤、警告不过滤），打开「处理器」也会看到内存 / 磁盘的
警告，整页还被判成「有警告」。

现在 manager 额外产出 ``warning_entries``（带 ``模块``），详情页按类别过滤；
``warnings`` 保持字符串列表，CLI 终端输出与 JSON 导出的形状不变。
"""
import pytest

from core.base import BaseCollector
from core.manager import CollectResult, CollectorManager
from gui.pages.detail import CategoryDetailPage


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


def _result() -> CollectResult:
    return CollectResult(
        data={"cpu": {"名称": "Fake CPU"}, "memory": {"总容量_GB": 48.0}},
        errors=[],
        warnings=["无法获取内存条详细信息", "磁盘 SMART 需管理员权限"],
        warning_entries=[
            {"模块": "memory", "警告": "无法获取内存条详细信息"},
            {"模块": "storage", "警告": "磁盘 SMART 需管理员权限"},
        ],
        elapsed_seconds=1.0,
    )


def test_detail_hides_other_category_warnings(qapp):
    page = CategoryDetailPage()
    page.set_category("cpu")
    page.set_result(_result())
    _errors, warnings = page._messages()
    assert warnings == []


def test_detail_shows_own_category_warning(qapp):
    page = CategoryDetailPage()
    page.set_category("memory")
    page.set_result(_result())
    _errors, warnings = page._messages()
    assert warnings == ["无法获取内存条详细信息"]


def test_detail_falls_back_when_no_entries(qapp):
    """旧结果 / 手工构造的 CollectResult 没有模块信息 → 保持全量显示（不过滤）。"""
    result = CollectResult(
        data={"cpu": {"名称": "Fake CPU"}},
        errors=[],
        warnings=["只有字符串的警告"],
        elapsed_seconds=1.0,
    )
    page = CategoryDetailPage()
    page.set_category("cpu")
    page.set_result(result)
    _errors, warnings = page._messages()
    assert warnings == ["只有字符串的警告"]


class _WarnCollector(BaseCollector):
    name = "memory"
    label = "内存"
    order = 1

    def collect(self) -> dict:
        return {"总容量_GB": 48.0, "_警告": ["内存条详情读不到"]}


def test_manager_collects_warning_entries():
    """manager 提取 ``_警告`` 时同时产出带模块名的条目，字符串列表形状不变。"""
    manager = CollectorManager()
    manager.register(_WarnCollector())
    result = manager.collect(parallel=False)

    assert result.warnings == ["内存条详情读不到"]
    assert result.warning_entries == [{"模块": "memory", "警告": "内存条详情读不到"}]
    assert "_警告" not in result.data["memory"]
