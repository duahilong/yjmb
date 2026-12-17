"""
tests/test_sampling_lifecycle.py - 实时采样线程与会话生命周期（第三轮审查 TOP 2）

覆盖：
1. ``utils/lhm/exclusive`` 互斥闸门；
2. ``sensor_error`` 只在原因变化时发（以前每次线程重启都重复弹「需要管理员权限」）；
3. 阻塞的 Open / 补开 memory 组**之前**先发一帧 psutil（以前整条循环停摆，曲线冻结几秒）；
4. 连续读失败 → 关会话 + 退避重开（以前一次瞬时故障后永久空白、只能重启程序）；
5. ``run()`` 无论怎么退出都关会话（以前没有 try/finally，异常会泄漏 Computer → 双 Computer）；
6. ``stop_live_cpu()`` 返回「是否已收尾」（关窗流程据此决定要不要 ignore 事件再等一轮）。

全部用假会话 / 打桩，不打开真实 LHM、不安装驱动。
"""
import time

import pytest

from gui import live_cpu
from utils.lhm import exclusive


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    yield app


@pytest.fixture(autouse=True)
def _clean_gate():
    """每个用例前后都把闸门恢复成空闲，避免互相影响。"""
    exclusive.release()
    yield
    exclusive.release()


# ---------------------------------------------------------------- 闸门

def test_exclusive_gate_blocks_and_releases():
    assert exclusive.acquire(0.0) is True
    exclusive.hold()
    assert exclusive.acquire(0.0) is False       # 有人持有 → 立即失败
    assert exclusive.is_free() is False
    exclusive.release()
    assert exclusive.acquire(0.0) is True
    assert exclusive.is_free() is True


def test_exclusive_acquire_times_out_without_blocking_forever():
    exclusive.hold()
    start = time.perf_counter()
    assert exclusive.acquire(0.2) is False
    assert time.perf_counter() - start < 1.0     # 超时可控，不会无限等
    exclusive.release()


# ---------------------------------------------------------------- 信号

def test_sensor_error_emitted_only_when_reason_changes(qapp):
    from PySide6.QtCore import Qt

    worker = live_cpu.LiveCpuWorker()
    seen: list[str] = []
    worker.sensor_error.connect(lambda m: seen.append(m), Qt.ConnectionType.DirectConnection)

    worker._emit_sensor_error("需要管理员权限")
    worker._emit_sensor_error("需要管理员权限")     # 同一原因不重复发
    worker._emit_sensor_error("传感器不可用")
    assert seen == ["需要管理员权限", "传感器不可用"]


def test_frame_is_emitted_before_blocking_open(qapp, monkeypatch):
    """Open / 补开会阻塞几秒：必须先把这一帧的 psutil 数据发出去。"""
    from PySide6.QtCore import Qt

    emitted: list[dict] = []
    frames_before_open: list[int] = []

    def fake_open(self, groups=("cpu", "motherboard", "gpu")):
        frames_before_open.append(len(emitted))

    monkeypatch.setattr(live_cpu.LiveCpuWorker, "_open_sensors", fake_open)
    monkeypatch.setattr(live_cpu, "_SENSORS_ALLOWED", True)

    worker = live_cpu.LiveCpuWorker(interval_ms=250, sensor_every=1)
    worker.sample.connect(lambda p: emitted.append(p), Qt.ConnectionType.DirectConnection)
    worker._session = None
    worker._sensor_open_attempts = 0
    worker._memory_pending = False

    worker.start()
    time.sleep(0.7)
    worker.requestInterruption()
    assert worker.wait(3000)

    assert frames_before_open, "应该至少尝试过一次打开传感器"
    assert all(count >= 1 for count in frames_before_open), frames_before_open


# ---------------------------------------------------------------- 自愈 / 收尾

class _DummySession:
    sensor_groups = ()
    is_admin = False
    available = True

    def close(self):
        pass

    def refresh_values_for(self, *args, **kwargs):
        return None


def test_consecutive_read_failures_close_session_and_back_off(qapp, monkeypatch):
    closed = {"n": 0}
    original_close = live_cpu.LiveCpuWorker._close_sensors

    def spy_close(self):
        closed["n"] += 1
        original_close(self)

    monkeypatch.setattr(live_cpu.LiveCpuWorker, "_read_sensors", lambda self: None)
    monkeypatch.setattr(live_cpu.LiveCpuWorker, "_open_sensors",
                        lambda self, groups=("cpu",): None)
    monkeypatch.setattr(live_cpu.LiveCpuWorker, "_close_sensors", spy_close)
    monkeypatch.setattr(live_cpu, "_SENSORS_ALLOWED", True)

    worker = live_cpu.LiveCpuWorker(interval_ms=250, sensor_every=1)
    worker._session = _DummySession()
    worker._memory_pending = False

    worker.start()
    time.sleep(1.6)
    worker.requestInterruption()
    assert worker.wait(3000)

    assert worker._session is None            # 会话被关掉，准备重开
    assert worker._reopen_not_before > 0      # 并且有退避，不会每帧都去撞
    assert closed["n"] >= 1


def test_run_closes_session_even_when_loop_raises(qapp, monkeypatch):
    closed = {"n": 0}

    def boom(self):
        raise RuntimeError("模拟单帧异常")

    def spy_close(self):
        closed["n"] += 1

    monkeypatch.setattr(live_cpu.LiveCpuWorker, "_run_loop", boom)
    monkeypatch.setattr(live_cpu.LiveCpuWorker, "_close_sensors", spy_close)

    worker = live_cpu.LiveCpuWorker()
    worker.start()
    assert worker.wait(3000)
    assert not worker.isRunning()
    assert closed["n"] == 1                   # finally 里关掉了会话


# ---------------------------------------------------------------- stop_live_cpu

class _StubWorker:
    def __init__(self, running: bool):
        self._running = running
        self.stopped = 0

    def isRunning(self) -> bool:
        return self._running

    def stop(self, wait_ms: int = 0):
        self.stopped += 1

    def _close_sensors(self):
        pass


def test_stop_live_cpu_reports_unfinished_thread(monkeypatch):
    monkeypatch.setattr(live_cpu, "_worker", _StubWorker(running=True))
    # 线程仍在跑（stop 只是发中断请求）→ 返回 False，关窗流程据此再等一轮
    assert live_cpu.stop_live_cpu(wait_ms=100) is False


def test_stop_live_cpu_reports_finished_when_no_thread(monkeypatch):
    monkeypatch.setattr(live_cpu, "_worker", None)
    assert live_cpu.stop_live_cpu() is True
