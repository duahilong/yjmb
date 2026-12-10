"""
gui/live_cpu.py - 总览页 CPU 卡片的实时采样线程

数据来源与节奏（依据 tools/bench_live_refresh.py 实测）：

| 指标 | 来源 | 单次成本 |
|---|---|---|
| CPU 占用 | ``psutil.cpu_percent`` | 约 1~5 ms |
| CPU 温度 / 风扇 | LHM ``cpu`` + ``motherboard`` 组 | **每次 refresh 约 375 ms** |

所以两者用不同节奏：**占用每秒采一次（几乎免费），温度与风扇每 3 秒刷一次**。
按 1Hz 连续调 LHM 会占掉近 40% 单核，那不可接受。

线程约束：
- LHM 的 ``Computer`` 只能在**一个**线程里用，整个生命周期都在本线程内。
- 采集批次（``core.manager._lhm_batch``）会另开一个 Computer，所以
  **开始采集前必须先 ``stop_live_cpu()``**，采集结束后再启动，避免两个
  Computer 同时持有驱动句柄。
"""
from __future__ import annotations

from collections import deque

from PySide6.QtCore import QThread, Signal

from utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_INTERVAL_MS = 1000      # 占用采样间隔
DEFAULT_SENSOR_EVERY = 3        # 每 N 次采样刷新一次温度/风扇


class LiveCpuWorker(QThread):
    """后台采样 CPU 占用与温度/风扇，通过 ``sample`` 信号推给界面。"""

    # dict: load / temp / fan / power / memory_load / memory_temps，读不到的项为 None
    sample = Signal(object)
    # 传感器不可用时的原因（只发一次），界面据此显示「需管理员」之类提示
    sensor_error = Signal(str)

    def __init__(self, interval_ms: int = DEFAULT_INTERVAL_MS,
                 sensor_every: int = DEFAULT_SENSOR_EVERY, parent=None):
        super().__init__(parent)
        self._interval_ms = max(250, int(interval_ms))
        self._sensor_every = max(1, int(sensor_every))
        self._session = None

    # ------------------------------------------------------------ 线程

    def run(self) -> None:  # noqa: D102
        try:
            import psutil
        except Exception:
            logger.debug("psutil 不可用，实时 CPU 采样取消")
            return

        psutil.cpu_percent(interval=None)  # 预热，建立采样基线
        psutil.virtual_memory()           # 同上

        # 先发一次只有 psutil 的采样：内存组打开要 3 秒（DIMM SPD 走 SMBus），
        # 不能让曲线在打开期间一片空白。
        self.sample.emit({
            "load": 0.0, "temp": None, "fan": None, "power": None,
            "memory_load": None, "memory_temps": None, "sensors_ready": False,
        })
        self._open_sensors()

        tick = 0
        cached = {"temp": None, "fan": None, "power": None, "memory_temps": None}
        while not self.isInterruptionRequested():
            load = None
            memory_load = None
            try:
                load = psutil.cpu_percent(interval=None)
                memory_load = psutil.virtual_memory().percent
            except Exception:
                pass

            if tick % self._sensor_every == 0 and self._session is not None:
                fresh = self._read_sensors() or {}
                for key in cached:
                    if fresh.get(key) is not None:
                        cached[key] = fresh[key]

            payload = {
                "load": load,
                "temp": cached.get("temp"),
                "fan": cached.get("fan"),
                "power": cached.get("power"),
                "memory_load": memory_load,
                "memory_temps": cached.get("memory_temps"),
                "sensors_ready": self._session is not None,
            }
            if not self.isInterruptionRequested():
                self.sample.emit(payload)

            tick += 1
            # 用可中断的等待，避免 stop() 之后还要等满一个周期
            remaining = self._interval_ms
            while remaining > 0 and not self.isInterruptionRequested():
                chunk = min(100, remaining)
                self.msleep(chunk)
                remaining -= chunk

        self._close_sensors()

    def stop(self) -> None:
        """请求停止并等待线程收尾（含关闭 LHM 会话）。"""
        self.requestInterruption()
        if self.isRunning():
            self.wait(3000)
        self._close_sensors()

    # ------------------------------------------------------------ 传感器

    def _open_sensors(self) -> None:
        try:
            from utils.lhm.session import LhmSession

            # 内存组读 DIMM SPD 需要约 2.3 秒（一次性开销），换来每根内存条的
            # 温度；之后每次 refresh 只多约 30ms。
            session = LhmSession(
                enable_sensors=True,
                sensor_groups=("cpu", "motherboard", "memory"),
            )
            if not session.available:
                self.sensor_error.emit(session.error or "传感器不可用")
                session.close()
                return
            if not session.is_admin:
                # 非管理员能开的组很少，仍保留实例但不会有温度
                self.sensor_error.emit("需要管理员权限才能读取 CPU 温度与风扇")
            self._session = session
        except Exception as exc:  # pragma: no cover - 取决于运行环境
            logger.debug("打开实时传感器失败: %s", exc)
            self.sensor_error.emit(str(exc))

    def _read_sensors(self) -> dict | None:
        if self._session is None:
            return None
        try:
            snapshot = self._session.refresh()
        except Exception:
            return None
        if snapshot is None or not getattr(snapshot, "available", False):
            return None

        from utils.lhm import memory_info

        return {
            "temp": snapshot.first_value("cpu", "Temperature", "CPU Package"),
            "fan": snapshot.first_value("motherboard", "Fan", "CPU Fan"),
            "power": snapshot.first_value("cpu", "Power", "CPU Package"),
            # 有几根报几根；一根都没有就是空列表
            "memory_temps": memory_info.extract_dimm_temps(snapshot),
        }

    def _close_sensors(self) -> None:
        session, self._session = self._session, None
        if session is not None:
            try:
                session.close()
            except Exception:
                pass


# ---------------------------------------------------------------- 生命周期

_worker: LiveCpuWorker | None = None


def worker() -> LiveCpuWorker:
    """返回全局唯一的采样线程实例（未创建则创建，不启动）。

    信号只适合连一次，所以这里把实例做成长期存在的：
    ``start_live_cpu`` / ``stop_live_cpu`` 只控制线程起停，不重建对象。
    """
    global _worker
    if _worker is None:
        _worker = LiveCpuWorker()
    return _worker


def start_live_cpu(interval_ms: int = DEFAULT_INTERVAL_MS,
                   sensor_every: int = DEFAULT_SENSOR_EVERY) -> LiveCpuWorker:
    """启动采样线程（已运行则直接返回）。"""
    instance = worker()
    instance._interval_ms = max(250, int(interval_ms))
    instance._sensor_every = max(1, int(sensor_every))
    if not instance.isRunning():
        instance.start()
    return instance


def stop_live_cpu() -> None:
    """停止采样并释放 LHM 会话（对象保留，供下次复用）。"""
    instance = _worker
    if instance is not None and instance.isRunning():
        instance.stop()
    elif instance is not None:
        instance._close_sensors()


def is_running() -> bool:
    return _worker is not None and _worker.isRunning()
