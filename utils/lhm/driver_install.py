"""
utils/lhm/driver_install.py - 随 EXE 分发的 PawnIO 驱动：检测 + 静默安装

## 为什么需要这一步

CPU 温度/功耗/电压、主板 SuperIO、内存 SPD 都要读 MSR 与 I/O 端口，这是
ring0 特权操作，用户态程序无权执行。LibreHardwareMonitor 自身只带 PawnIO 的
"模块"（``LibreHardwareMonitor.Resources.PawnIo.*.bin``），驱动本体必须装进
系统，所以本程序把官方安装器打进 EXE，首次启动时自动静默安装 —— 用户
不需要单独装任何东西。

## 安全与体积约束

- 安装器是 PawnIO 官方签名文件，许可证明确允许「原样分发」；
  因此**只解压、不改写**，并用 **SHA256 固定**校验（被替换就拒绝执行）。
- 体积 3.4MB，只在"缺驱动"时才解压到临时目录执行，正常启动零开销。
- 使用 ``utils.subprocess_safe`` 调用，避免闪控制台窗口。
- 本程序的 manifest 已经是 ``requireAdministrator``，所以安装器继承管理员权限，
  不会二次弹 UAC。

## 行为约定

``ensure_installed()`` 是幂等且安静的：

| 情况 | 行为 |
|---|---|
| 已装（`.sys` 在）且未被禁用 | 直接返回 ``already``（服务是否已加载不影响，PawnIO 按需启动） |
| 已装但被禁用（Start=4） | 返回 ``disabled``，由界面提示用户修正 |
| 未装 / 卸载残留（``partial``） + 有内嵌安装器 | 静默安装，返回 ``installed`` / ``failed`` |
| 未装 + 无内嵌安装器（源码运行） | 返回 ``missing`` |
"""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import threading

from utils.logger import get_logger

logger = get_logger(__name__)

#: 随包分发的安装器版本（与 assets/pawnio/README.md 保持一致）
EXPECTED_VERSION = "2.2.0"
#: 只认这一个二进制；哈希不符直接拒绝执行
EXPECTED_SHA256 = "1F519A22E47187F70A1379A48CA604981C4FCF694F4E65B734AAA74A9FBA3032"
INSTALLER_NAME = "PawnIO_setup.exe"

#: 安装器返回码
RC_OK = 0
RC_ALREADY = 183  # ERROR_ALREADY_EXISTS

_RESULT_CACHE: str | None = None
_LOCK = threading.Lock()


def installer_path() -> str:
    """内嵌安装器路径；没有返回空串。

    打包后在 ``_MEIPASS/assets/pawnio/``；源码模式在仓库同目录，便于开发验证。
    可用环境变量 ``HWINFO_PAWNIO_SETUP`` 覆盖（测试用）。
    """
    override = os.environ.get("HWINFO_PAWNIO_SETUP")
    if override:
        return override if os.path.isfile(override) else ""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = os.path.join(meipass, "assets", "pawnio", INSTALLER_NAME)
        return candidate if os.path.isfile(candidate) else ""
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidate = os.path.join(here, "assets", "pawnio", INSTALLER_NAME)
    return candidate if os.path.isfile(candidate) else ""


def _sha256(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest().upper()


def verify_installer(path: str) -> bool:
    """校验安装器哈希（防止被替换/损坏）。"""
    try:
        return _sha256(path) == EXPECTED_SHA256
    except Exception:
        return False


def ensure_installed(force: bool = False) -> str:
    """确保 PawnIO 可用，返回状态字符串。

    返回值：``already`` / ``installed`` / ``disabled`` / ``missing`` / ``failed``
    / ``untrusted``（安装器哈希不符）/ ``error``。
    结果按进程缓存（``force=True`` 可绕过），避免每次启动都查注册表/装一遍。
    """
    global _RESULT_CACHE
    with _LOCK:
        if _RESULT_CACHE is not None and not force:
            return _RESULT_CACHE
        status = _ensure_installed_locked()
        _RESULT_CACHE = status
        return status


def _ensure_installed_locked() -> str:
    from utils.lhm import driver_status

    if driver_status.pawnio_installed():
        if driver_status.service_disabled():
            logger.warning("PawnIO 已安装但服务被禁用（Start=4），传感器不可用")
            return "disabled"
        # 已装且未被禁用：PawnIO 是 Start=3 按需启动，服务此刻没在跑是正常的，
        # LHM 打开会话时会加载它 —— 这里不能因为「没在运行」就重装。
        return "already"

    state = driver_status.install_state()
    if state == "partial":
        logger.info("检测到 PawnIO 卸载残留（注册表键在、.sys 不在），重新安装")

    path = installer_path()
    if not path:
        logger.info("没有内嵌 PawnIO 安装器（源码模式或未打包）")
        return "missing"
    if not verify_installer(path):
        logger.error("PawnIO 安装器校验失败，拒绝执行: %s", path)
        return "untrusted"

    # 复制到私有临时目录再执行：安装器可能要求同目录写文件
    workdir = tempfile.mkdtemp(prefix="hwinfo-pawnio-")
    target = os.path.join(workdir, INSTALLER_NAME)
    try:
        with open(path, "rb") as src, open(target, "wb") as dst:
            while True:
                chunk = src.read(1024 * 1024)
                if not chunk:
                    break
                dst.write(chunk)

        from utils import subprocess_safe

        logger.info("开始静默安装 PawnIO 驱动: %s", target)
        result = subprocess_safe.run(
            [target, "-install", "-silent"], timeout=180
        )
        code = result.returncode
        installed_now = driver_status.pawnio_installed()
        logger.info("PawnIO 安装器返回码: %s（装后可见=%s）", code, installed_now)
        if code == RC_OK:
            return "installed" if installed_now else "failed"
        if code == RC_ALREADY:
            # 183 = ERROR_ALREADY_EXISTS：安装器认为已装。只有在 .sys 真的存在时
            # 才可信；否则可能是残留状态，需要重新安装。
            return "already" if installed_now else "failed"
        return "failed"
    except subprocess.TimeoutExpired:
        logger.error("PawnIO 安装超时")
        return "failed"
    except Exception:
        logger.exception("PawnIO 安装失败")
        return "error"
    finally:
        # 安装器可能在同目录留下子目录/临时文件，os.remove + os.rmdir 清不掉，
        # 会残留 3.4MB；用 rmtree 一次清干净（失败只记日志，不影响结果）。
        try:
            shutil.rmtree(workdir, ignore_errors=True)
        except Exception:  # pragma: no cover - rmtree(ignore_errors) 基本不抛
            logger.debug("清理临时目录失败: %s", workdir)


def reset_cache() -> None:
    """清空结果缓存（测试 / 用户点"重新安装"时用）。"""
    global _RESULT_CACHE
    with _LOCK:
        _RESULT_CACHE = None
