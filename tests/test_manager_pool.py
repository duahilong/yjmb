"""
tests/test_manager_pool.py - 采集调度的线程模型（第三轮审查 TOP 3）

旧实现用模块级共享 ``ThreadPoolExecutor``，实测有三个问题：
- ``max_workers`` 由首次 submit 决定，之后类别变多也不扩容（先采 2 个再采 4 个：1.12s，应约 0.5s）；
- 线程非 daemon：一次 WMI 挂死会让进程在解释器退出时 join 卡住（实测 60s 仍存活）；
- 超时后旧 worker 永久占用池容量，累积两次后所有刷新都排队超时。

现在每轮为每个 collector 起一个 daemon 线程 + ``Future``；顺序路径也加了单模块超时。
这些用例全部打桩掉 LHM 批次（不开真实会话、不装驱动）。
"""
import threading
import time

import pytest

from core.base import BaseCollector
from core.manager import CollectorManager, _run_in_daemon_thread


class _Slow(BaseCollector):
    def __init__(self, name: str, seconds: float, order: int = 1):
        self.name = name
        self.label = name
        self.order = order
        self._seconds = seconds

    def collect(self) -> dict:
        time.sleep(self._seconds)
        return {"ok": self.name}


class _Hang(_Slow):
    def __init__(self, name: str, order: int = 1):
        super().__init__(name, 30.0, order)


@pytest.fixture(autouse=True)
def _no_lhm(monkeypatch):
    """只验证线程模型：把 LHM 批次换成一个空上下文管理器。"""
    import core.manager as manager_mod

    class _Batch:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(
        manager_mod,
        "_lhm_batch",
        lambda categories, enable_sensors=None, settings=None: _Batch(),
    )


def test_workers_are_daemon_threads():
    """daemon 线程不会在解释器退出时被 join —— 挂死的采集器拖不住进程。"""
    future = _run_in_daemon_thread(lambda: threading.current_thread().daemon)
    assert future.result(timeout=5) is True


def test_parallelism_is_not_pinned_by_first_call():
    first = CollectorManager()
    for index in range(2):
        first.register(_Slow(f"a{index}", 0.2))
    first.collect(parallel=True)

    second = CollectorManager()
    for index in range(4):
        second.register(_Slow(f"b{index}", 0.3))
    start = time.perf_counter()
    result = second.collect(parallel=True)
    elapsed = time.perf_counter() - start

    assert set(result.data) == {f"b{index}" for index in range(4)}
    assert elapsed < 0.9, f"4 个 0.3s 的采集器并行应约 0.3s，实际 {elapsed:.2f}s"


def test_hung_collector_times_out_and_does_not_poison_next_batch():
    mgr = CollectorManager()
    mgr.TIMEOUT = 1
    mgr.GRACE = 0
    mgr.register(_Hang("hang"))
    mgr.register(_Slow("fast", 0.05, order=2))

    start = time.perf_counter()
    result = mgr.collect(parallel=True)
    elapsed = time.perf_counter() - start

    assert elapsed < 5, f"挂死采集器应在整体超时内返回，实际 {elapsed:.2f}s"
    assert any(entry["模块"] == "hang" for entry in result.errors)
    assert "fast" in result.data

    # 下一轮不受上一轮挂死线程影响（旧实现挂死 worker 会永久占用池容量）
    healthy = CollectorManager()
    healthy.register(_Slow("ok", 0.05))
    start = time.perf_counter()
    healthy_result = healthy.collect(parallel=True)
    assert time.perf_counter() - start < 3
    assert "ok" in healthy_result.data


def test_sequential_path_honours_module_timeout():
    """顺序路径以前没有超时：``collect.timeout`` 静默失效，WMI 卡死 = 整轮卡死。"""
    mgr = CollectorManager()
    mgr.TIMEOUT = 1
    mgr.register(_Hang("seq_hang"))
    mgr.register(_Slow("seq_ok", 0.05, order=2))

    start = time.perf_counter()
    result = mgr.collect(parallel=False)
    elapsed = time.perf_counter() - start

    assert elapsed < 5, f"顺序路径也应在单模块超时后继续，实际 {elapsed:.2f}s"
    assert any("超时" in entry["错误"] for entry in result.errors)
    assert "seq_ok" in result.data
