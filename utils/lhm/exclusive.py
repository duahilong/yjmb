"""
utils/lhm/exclusive.py - 进程内 LHM 会话互斥闸门

**为什么需要**：LHM 的 ``Computer`` 不是线程安全的，而且带传感器的会话不能两个同时持有
PawnIO 驱动句柄。实时采样线程（``gui/live_cpu.py``）和采集批次
（``core/manager.py::_lhm_batch``）都会各开一个会话，以前靠"先发停止请求、再起批次"
这种时序约定来避开，实际上存在重叠窗口（第三轮审查：手动刷新时最坏约 1.1s）。

这里用一个 ``Event`` 做闸门：
- 持有会话的一方 :func:`hold`（闸门关闭）；
- 关闭会话时 :func:`release`（闸门打开）；
- 另一方在**自己的线程里** :func:`acquire` 等待（带超时，绝不无限等）。

超时后仍然放行并由调用方记日志——宁可短暂双持，也不要把采集线程卡死。
"""
from __future__ import annotations

import threading

#: set = 空闲（没有会话被持有）；clear = 有人持有
_gate = threading.Event()
_gate.set()


def hold() -> None:
    """声明「我持有 LHM 会话」。"""
    _gate.clear()


def release() -> None:
    """声明「我已释放 LHM 会话」（幂等）。"""
    _gate.set()


def acquire(timeout_s: float = 3.0) -> bool:
    """等到对方让出会话；返回是否真的拿到闸门（超时返回 ``False``）。"""
    return _gate.wait(timeout_s)


def is_free() -> bool:
    """当前是否没有会话被持有。"""
    return _gate.is_set()
