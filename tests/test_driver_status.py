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
    assert set(data) == {
        "pawnio_installed",
        "pawnio_running",
        "pawnio_service_disabled",
        "pawnio_service_state",
        "dotnet_runtime",
    }
    assert isinstance(data["pawnio_installed"], bool)
    assert isinstance(data["pawnio_service_disabled"], bool)
    assert data["pawnio_service_state"] is None or isinstance(data["pawnio_service_state"], int)


def test_pawnio_detection_does_not_raise():
    """读注册表失败（权限/环境）也不能抛异常。"""
    assert isinstance(driver_status.pawnio_installed(), bool)
    assert isinstance(driver_status.pawnio_running(), bool)
    assert isinstance(driver_status.service_disabled(), bool)
    assert driver_status.service_state() is None or isinstance(driver_status.service_state(), int)
    assert driver_status.install_state() in ("absent", "partial", "installed")


# ---------------------------------------------------------------- 状态语义


def test_running_requires_service_actually_running(monkeypatch):
    """装了（.sys 在）+ 没被禁用，但服务当前没在跑 → 不算 running。"""
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "service_disabled", lambda: False)
    monkeypatch.setattr(driver_status, "service_state", lambda: 1)  # STOPPED
    assert driver_status.pawnio_running() is False


def test_running_true_when_service_running(monkeypatch):
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "service_disabled", lambda: False)
    monkeypatch.setattr(driver_status, "service_state", lambda: 4)  # RUNNING
    assert driver_status.pawnio_running() is True


def test_running_false_when_disabled_even_if_state_running(monkeypatch):
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "service_disabled", lambda: True)
    monkeypatch.setattr(driver_status, "service_state", lambda: 4)
    assert driver_status.pawnio_running() is False


def test_running_false_when_not_installed(monkeypatch):
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    monkeypatch.setattr(driver_status, "service_state", lambda: 4)
    assert driver_status.pawnio_running() is False


def test_install_state_partial_when_sys_missing(monkeypatch):
    """注册表键还在、.sys 没了（卸载残留）→ partial，交给安装器重装。"""
    monkeypatch.setattr(driver_status, "_open_service_key", lambda: object())
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    assert driver_status.install_state() == "partial"


def test_install_state_absent_without_key(monkeypatch):
    monkeypatch.setattr(driver_status, "_open_service_key", lambda: None)
    assert driver_status.install_state() == "absent"


# ---------------------------------------------------------------- .sys 判定


def test_missing_image_path_is_not_installed(monkeypatch):
    """键在但没有 ImagePath：无法证明驱动还在 → 按未安装处理（0.9.2 修正）。"""
    monkeypatch.setattr(driver_status, "_read_image_path", lambda: None)
    assert driver_status.pawnio_installed() is False


def test_image_path_pointing_at_missing_sys_is_not_installed(monkeypatch, tmp_path):
    monkeypatch.setattr(driver_status, "_read_image_path", lambda: str(tmp_path / "PawnIO.sys"))
    assert driver_status.pawnio_installed() is False


def test_image_path_pointing_at_existing_sys_is_installed(monkeypatch, tmp_path):
    sys_file = tmp_path / "PawnIO.sys"
    sys_file.write_bytes(b"x")
    monkeypatch.setattr(driver_status, "_read_image_path", lambda: f'"{sys_file}"')
    assert driver_status.pawnio_installed() is True


def test_systemroot_prefix_is_expanded(monkeypatch, tmp_path):
    """ImagePath 写成 \\SystemRoot\\... 时要按 %SystemRoot% 展开后再判断文件。"""
    sys_file = tmp_path / "PawnIO.sys"
    sys_file.write_bytes(b"x")
    monkeypatch.setenv("SystemRoot", str(tmp_path))
    monkeypatch.setattr(driver_status, "_read_image_path", lambda: r"\SystemRoot\PawnIO.sys")
    assert driver_status.pawnio_installed() is True
