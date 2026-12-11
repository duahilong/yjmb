"""tests/test_driver_status.py - 传感器可读性诊断

对照机现象：处理器卡片只有 `0 W`、没有温度，内存卡片写「内存温度需管理员权限」。
根因是**没装 PawnIO 驱动**（MSR/SMBus 走内核驱动），不是权限也不是程序 bug。
这里测诊断与提示文案的判定逻辑。
"""
import pytest

from utils.lhm import driver_status


def test_sensor_hint_when_driver_missing(monkeypatch):
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    assert driver_status.sensor_hint() == "温度需 PawnIO 驱动"


def test_sensor_hint_when_driver_disabled(monkeypatch):
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "pawnio_running", lambda: False)
    assert "启动" in driver_status.sensor_hint()


def test_sensor_hint_when_driver_present_but_unreadable(monkeypatch):
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "pawnio_running", lambda: True)
    hint = driver_status.sensor_hint()
    assert "PawnIO" not in hint


def test_diagnostics_shape():
    data = driver_status.diagnostics()
    assert set(data) == {"pawnio_installed", "pawnio_running", "dotnet_runtime"}
    assert isinstance(data["pawnio_installed"], bool)


def test_pawnio_detection_does_not_raise():
    """读注册表失败（权限/环境）也不能抛异常。"""
    assert isinstance(driver_status.pawnio_installed(), bool)
    assert isinstance(driver_status.pawnio_running(), bool)
