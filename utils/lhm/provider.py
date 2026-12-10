"""
utils/lhm/provider.py - 一次采集批次内共享的 LHM 会话

**为什么不能每个 collector 自己 Open()**：本机实测 ``Open()`` 非管理员约 1 秒、
管理员约 4 秒；并行采集时如果 4 个模块各开一个 ``Computer``，既慢又可能争抢
驱动句柄。因此由 ``CollectorManager`` 在一次采集的**最外层**开一个会话，
各 collector 通过本模块取数，采集结束统一关闭。

同一批次内 ``snapshot()`` 只真正刷新一次（后续返回缓存），避免并行模块重复
遍历硬件树；静态 SMBIOS 同样只读一次。

线程模型：``Computer`` 非线程安全，所有访问都在本模块的锁内完成。
"""
from __future__ import annotations

import threading

from utils.lhm.session import LhmSession, LhmSnapshot

_LOCK = threading.RLock()

# 当前批次状态
_session: LhmSession | None = None
_snapshot: LhmSnapshot | None = None
_smbios: dict | None = None
_depth = 0          # 嵌套 open/close 计数
_categories: tuple = ()


class LhmBatch:
    """批次句柄。通常由 ``open_batch()`` 返回，配合 ``with`` 使用。"""

    __slots__ = ("started",)

    def __init__(self, started: bool):
        self.started = started

    def __enter__(self) -> "LhmBatch":
        return self

    def __exit__(self, *exc_info) -> None:
        # 只有真正开启过批次的句柄才允许关闭，避免未计数的句柄误减深度
        if self.started:
            close_batch()


def open_batch(categories=("cpu", "motherboard", "memory", "gpu", "storage"),
               enable_sensors: bool = False,
               sensor_groups=None) -> LhmBatch:
    """开启一个共享会话批次。

    重复调用是安全的：嵌套调用只增加计数，最外层退出时才真正 ``Open()``/``Close()``。

    ``enable_sensors=False``（默认）只需要 SMBIOS 静态信息，不开启硬件组、
    不刷新硬件树；做传感器展示时再打开。

    ``sensor_groups`` 单独控制传感器开哪些组——实测各组代价差异极大
    （memory 组读 DIMM SPD 要 2.3 秒），默认只开 gpu。
    """
    global _session, _snapshot, _smbios, _depth, _categories
    with _LOCK:
        if _depth == 0:
            _snapshot = None
            _smbios = None
            _categories = tuple(categories or ())
            _session = LhmSession(
                categories=_categories,
                enable_sensors=enable_sensors,
                sensor_groups=sensor_groups,
            )
        _depth += 1
        return LhmBatch(True)


def close_batch() -> None:
    """结束一个批次；最外层退出时关闭会话并清空缓存。"""
    global _session, _snapshot, _smbios, _depth
    with _LOCK:
        if _depth == 0:
            return
        _depth -= 1
        if _depth > 0:
            return
        session, _session = _session, None
        _snapshot = None
        _smbios = None
        if session is not None:
            session.close()


def is_active() -> bool:
    """当前是否有打开的批次"""
    with _LOCK:
        return _session is not None and _session.available


def is_admin() -> bool:
    """当前会话是否提权运行（无会话时为 False）。"""
    with _LOCK:
        return bool(_session and _session.is_admin)


def error() -> str:
    """当前会话的失败原因；正常时为空字符串。"""
    with _LOCK:
        return _session.error if _session else ""


def diagnostics() -> dict:
    """采集后的诊断快照，供 CLI ``--debug`` 与诊断导出使用。

    不打开新会话，只回报本批次留下的状态；批次结束后 ``open`` 为 False。
    """
    from utils.lhm import loader

    runtime = loader.get_runtime()
    with _LOCK:
        session = _session
        snap = _snapshot
    return {
        "runtime_available": runtime.available,
        "runtime_error": runtime.error,
        "dll_dir": runtime.dll_dir,
        "missing_optional": list(runtime.missing_optional),
        "session_open": session is not None and session.available,
        "session_error": session.error if session else "",
        "is_admin": bool(session.is_admin) if session else False,
        "sensors_enabled": bool(session.sensors_enabled) if session else False,
        "open_ms": session.open_ms if session else 0.0,
        "update_ms": snap.update_ms if snap is not None else 0.0,
        "nodes": len(snap.nodes()) if snap is not None else 0,
        "sensors": snap.sensor_count() if snap is not None else 0,
    }


def snapshot(refresh: bool = False) -> LhmSnapshot | None:
    """取本批次快照。未开启批次或会话不可用时返回 None。

    ``refresh=True`` 时强制重新遍历硬件树；默认复用首次结果，因为同一批次内
    静态规格不会变，重复刷新只是浪费 80~500ms。
    """
    global _snapshot
    with _LOCK:
        if _session is None or not _session.available:
            return None
        if _snapshot is None or refresh:
            _snapshot = _session.refresh()
        return _snapshot


def smbios() -> dict:
    """取本批次 SMBIOS 静态信息；同一批次内只读一次。"""
    global _smbios
    with _LOCK:
        if _session is None or not _session.available:
            return {}
        if _smbios is None:
            _smbios = _session.read_smbios() or {}
        return _smbios


def first_processor() -> dict | None:
    """SMBIOS 里的第一颗处理器信息；没有则返回 None。"""
    processors = smbios().get("processors") or []
    return processors[0] if processors else None


def reset() -> None:
    """强制清空状态（测试用）。"""
    global _session, _snapshot, _smbios, _depth
    with _LOCK:
        session, _session = _session, None
        _snapshot = None
        _smbios = None
        _depth = 0
        if session is not None:
            session.close()
