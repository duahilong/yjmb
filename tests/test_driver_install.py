"""tests/test_driver_install.py - 内嵌 PawnIO 安装器

需求：**用户不装任何东西**，EXE 自带驱动安装器，首次启动静默安装。
这里测：安装器发现、哈希校验、幂等返回码处理、异常不外溢。
"""
import os

import pytest

from utils.lhm import driver_install


# ---------------------------------------------------------------- 查找


def test_installer_found_in_repo():
    """源码模式下也能找到内嵌安装器（assets/pawnio）。"""
    path = driver_install.installer_path()
    assert path and os.path.isfile(path)
    assert path.endswith("PawnIO_setup.exe")


def test_installer_override_by_env(monkeypatch, tmp_path):
    fake = tmp_path / "PawnIO_setup.exe"
    fake.write_bytes(b"x")
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(fake))
    assert driver_install.installer_path() == str(fake)


def test_installer_missing_returns_empty(monkeypatch, tmp_path):
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(tmp_path / "nope.exe"))
    assert driver_install.installer_path() == ""


# ---------------------------------------------------------------- 校验


def test_shipped_installer_matches_pinned_hash():
    """仓库里带的安装器必须和我们钉住的 SHA256 一致（防替换/损坏）。"""
    path = driver_install.installer_path()
    if not path:
        pytest.skip("仓库未带安装器")
    assert driver_install.verify_installer(path) is True


def test_tampered_installer_is_rejected(monkeypatch, tmp_path):
    fake = tmp_path / "PawnIO_setup.exe"
    fake.write_bytes(b"not the real installer")
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(fake))
    assert driver_install.verify_installer(str(fake)) is False


# ---------------------------------------------------------------- 行为


def test_already_installed_short_circuits(monkeypatch):
    from utils.lhm import driver_status

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "pawnio_running", lambda: True)
    assert driver_install.ensure_installed(force=True) == "already"


def test_disabled_service_is_reported(monkeypatch):
    from utils.lhm import driver_status

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "service_disabled", lambda: True)
    assert driver_install.ensure_installed(force=True) == "disabled"


def test_installed_but_service_not_started_is_already(monkeypatch):
    """PawnIO 是 Start=3 按需启动：装好但服务此刻没在跑，不该重装、也不该报「禁用」。"""
    from utils.lhm import driver_status

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "service_disabled", lambda: False)
    monkeypatch.setattr(driver_status, "pawnio_running", lambda: False)
    assert driver_install.ensure_installed(force=True) == "already"


def test_missing_installer_is_reported(monkeypatch, tmp_path):
    from utils.lhm import driver_status

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(tmp_path / "none.exe"))
    assert driver_install.ensure_installed(force=True) == "missing"


def test_untrusted_installer_is_not_executed(monkeypatch, tmp_path):
    """哈希不符的安装器绝不能被执行。"""
    from utils.lhm import driver_status

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    fake = tmp_path / "PawnIO_setup.exe"
    fake.write_bytes(b"evil")
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(fake))
    assert driver_install.ensure_installed(force=True) == "untrusted"


def test_silent_install_success(monkeypatch, tmp_path):
    """模拟安装器返回 0，且注册表随后可见。"""
    from utils.lhm import driver_status
    from utils import subprocess_safe

    driver_install.reset_cache()
    state = {"installed": False}
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: state["installed"])

    fake = tmp_path / "PawnIO_setup.exe"
    fake.write_bytes(b"fake")
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(fake))
    monkeypatch.setattr(driver_install, "verify_installer", lambda p: True)

    calls = {}

    class Result:
        returncode = driver_install.RC_OK

    def fake_run(cmd, timeout=None, **kwargs):
        calls["cmd"] = cmd
        state["installed"] = True
        return Result()

    monkeypatch.setattr(subprocess_safe, "run", fake_run)
    assert driver_install.ensure_installed(force=True) == "installed"
    assert calls["cmd"][1:] == ["-install", "-silent"]


def test_installer_already_exists_code_reports_already(monkeypatch, tmp_path):
    from utils.lhm import driver_status
    from utils import subprocess_safe

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    # 先让它走到安装分支：第一次判断为未装
    flags = {"first": True}

    def installed():
        if flags["first"]:
            flags["first"] = False
            return False
        return True

    monkeypatch.setattr(driver_status, "pawnio_installed", installed)
    fake = tmp_path / "PawnIO_setup.exe"
    fake.write_bytes(b"fake")
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(fake))
    monkeypatch.setattr(driver_install, "verify_installer", lambda p: True)

    class Result:
        returncode = driver_install.RC_ALREADY

    monkeypatch.setattr(subprocess_safe, "run", lambda *a, **k: Result())
    # 183 只有在 .sys 真实存在时才算 "already"，否则按失败处理
    assert driver_install.ensure_installed(force=True) == "already"


def test_installer_failure_reported(monkeypatch, tmp_path):
    from utils.lhm import driver_status
    from utils import subprocess_safe

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    fake = tmp_path / "PawnIO_setup.exe"
    fake.write_bytes(b"fake")
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(fake))
    monkeypatch.setattr(driver_install, "verify_installer", lambda p: True)

    class Result:
        returncode = 5

    monkeypatch.setattr(subprocess_safe, "run", lambda *a, **k: Result())
    assert driver_install.ensure_installed(force=True) == "failed"


def test_timeout_is_reported(monkeypatch, tmp_path):
    import subprocess

    from utils.lhm import driver_status
    from utils import subprocess_safe

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    fake = tmp_path / "PawnIO_setup.exe"
    fake.write_bytes(b"fake")
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(fake))
    monkeypatch.setattr(driver_install, "verify_installer", lambda p: True)

    def boom(*a, **k):
        raise subprocess.TimeoutExpired(cmd="x", timeout=1)

    monkeypatch.setattr(subprocess_safe, "run", boom)
    assert driver_install.ensure_installed(force=True) == "failed"


def test_result_is_cached(monkeypatch):
    from utils.lhm import driver_status

    driver_install.reset_cache()
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
    monkeypatch.setattr(driver_status, "pawnio_running", lambda: True)
    assert driver_install.ensure_installed(force=True) == "already"
    # 缓存后不再查注册表
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    assert driver_install.ensure_installed() == "already"


def test_partial_install_state_triggers_reinstall(monkeypatch, tmp_path):
    """卸载残留（注册表键在、.sys 没了）必须判定为未安装并重新装。"""
    from utils.lhm import driver_status

    driver_install.reset_cache()
    # 模拟真实卸载后的状态：注册表键在，但 pawnio_installed 为 False
    monkeypatch.setattr(driver_status, "pawnio_installed", lambda: False)
    monkeypatch.setattr(driver_status, "install_state", lambda: "partial")

    fake = tmp_path / "PawnIO_setup.exe"
    fake.write_bytes(b"fake")
    monkeypatch.setenv("HWINFO_PAWNIO_SETUP", str(fake))
    monkeypatch.setattr(driver_install, "verify_installer", lambda p: True)

    from utils import subprocess_safe

    state = {"installed": False}

    class Result:
        returncode = driver_install.RC_OK

    def run(cmd, timeout=None, **kwargs):
        state["installed"] = True
        monkeypatch.setattr(driver_status, "pawnio_installed", lambda: True)
        return Result()

    monkeypatch.setattr(subprocess_safe, "run", run)
    assert driver_install.ensure_installed(force=True) == "installed"
