"""
utils/subprocess_safe.py - 子进程统一入口（禁止弹控制台窗口）

**为什么需要这个模块**：GUI 版 EXE 以 ``WINDOWS_GUI`` 子系统运行，没有自己的
控制台。此时任何子进程如果不显式禁止，Windows 会为它分配一个新的控制台窗口，
在用户看来就是「黑框一闪」。

实测证据（pythonw.exe 模拟无控制台父进程，调用 netsh）：

| creationflags | 观察到的可见控制台窗口 |
|---|---|
| 不传（默认） | **5 次** `PseudoConsoleWindow` |
| `CREATE_NO_WINDOW` | **0 次** |

因此本项目**所有**创建子进程的地方都必须走这里，不要直接调用
``subprocess.run`` / ``Popen``。单靠 ``CREATE_NO_WINDOW`` 足够了；
``startupinfo(SW_HIDE)`` 只是兜底（部分旧系统 / 特定程序会忽略标志位）。

用法::

    from utils.subprocess_safe import run, run_text

    out = run_text(["netsh", "wlan", "show", "interfaces"], timeout=5)
    result = run(["powershell", "-Command", "..."], timeout=10)
"""
from __future__ import annotations

import subprocess
import sys
from typing import Sequence


def no_window_flags() -> int:
    """返回禁止子进程创建控制台窗口的 creationflags。

    非 Windows 平台返回 0（该概念不存在）。
    ``CREATE_NO_WINDOW`` (0x08000000) 在 Windows 下始终可用；
    额外叠加 ``CREATE_NEW_PROCESS_GROUP`` 让子进程独立于父进程的 Ctrl+C，
    避免命令行场景下把信号级联到 GUI 进程。
    """
    if sys.platform != "win32":
        return 0
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    flags |= getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0x00000200)
    return flags


def hidden_startupinfo():
    """返回强制隐藏窗口的 STARTUPINFO，非 Windows 返回 None。

    这是 ``CREATE_NO_WINDOW`` 之外的兜底：极少数程序（自绘控制台或
    旧式安装器）会无视标志位自己开窗，``wShowWindow = SW_HIDE`` 能压住。
    """
    if sys.platform != "win32":
        return None
    startupinfo = subprocess.STARTUPINFO()
    startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startupinfo.wShowWindow = subprocess.SW_HIDE
    return startupinfo


def run(
    command: Sequence[str],
    timeout: float = 10,
    *,
    encoding: str | None = None,
    errors: str = "replace",
) -> subprocess.CompletedProcess:
    """执行命令并把输出捕获为文本，**不创建控制台窗口**。

    与 ``subprocess.run`` 的差别：
    - 强制 ``creationflags`` 与隐藏 ``startupinfo``；
    - 强制 ``capture_output=True``（子进程不能直接写 GUI 的 stdout）；
    - ``check=False``：返回码交给调用方判断，避免异常吞掉诊断信息。

    Raises:
        subprocess.TimeoutExpired: 超时
    """
    kwargs = {
        "capture_output": True,
        "text": True,
        "timeout": timeout,
        "encoding": encoding,
        "errors": errors,
        "creationflags": no_window_flags(),
    }
    startupinfo = hidden_startupinfo()
    if startupinfo is not None:
        kwargs["startupinfo"] = startupinfo
    return subprocess.run(list(command), **kwargs)


def run_text(command: Sequence[str], timeout: float = 10, *,
             encoding: str | None = None) -> str:
    """执行命令并返回 strip 后的 stdout；非零返回码抛 ``CalledProcessError``。"""
    result = run(command, timeout=timeout, encoding=encoding)
    if result.returncode != 0:
        raise subprocess.CalledProcessError(
            result.returncode, list(command), result.stdout, result.stderr
        )
    return (result.stdout or "").strip()
