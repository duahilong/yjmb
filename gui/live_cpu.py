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

import time
from collections import deque

from PySide6.QtCore import QThread, Signal

from utils.logger import get_logger

logger = get_logger(__name__)

DEFAULT_INTERVAL_MS = 1000      # 占用采样间隔
DEFAULT_SENSOR_EVERY = 3        # 每 N 次采样刷新一次温度/风扇
#: 传感器读数的新鲜度上限（秒）。超过就做一次真正的硬件刷新（Accept）；
#: 否则只读取缓存值（实测 2.4ms/帧 vs 62~81ms/帧）。
SENSOR_MAX_AGE_S = 1.0
#: 存储的刷新间隔（秒）。Accept 是几类里最贵的（机械盘实测 144.7ms），
#: 所以单独放慢：超过这个年龄才真正 Accept 一次，其余帧只读缓存值。
STORAGE_MAX_AGE_S = 6.0
#: 实时监控只刷新这几类硬件。跳过显卡（91.7ms）与存储（机械盘 144.7ms），
#: 否则每次刷新都要等它们，而对总览的 CPU/内存卡片毫无用处。
LIVE_CATEGORIES = ("cpu", "motherboard", "memory", "gpu")
#: 读不到温度时的那句原因（注册表 + SCM 查询）缓存多久
HINT_CACHE_S = 10.0


class LiveCpuWorker(QThread):
    """后台采样 CPU 占用与温度/风扇，通过 ``sample`` 信号推给界面。"""

    # dict: load / temp / fan / fan_name / fan_confidence / fans / power /
    #       memory_load / memory_temps / dimm_count / board_rows，读不到的项为 None
    sample = Signal(object)
    # 传感器不可用时的原因（只发一次），界面据此显示「需管理员」之类提示
    sensor_error = Signal(str)

    def __init__(self, interval_ms: int = DEFAULT_INTERVAL_MS,
                 sensor_every: int = DEFAULT_SENSOR_EVERY, parent=None):
        super().__init__(parent)
        self._interval_ms = max(250, int(interval_ms))
        self._sensor_every = max(1, int(sensor_every))
        self._session = None
        self._picker = None
        # 首帧温度出来之后要不要补开 memory 组（DIMM 温度）
        self._memory_pending = False
        # 开传感器失败次数：最多重试一次，避免每帧都撞昂贵的失败路径
        self._sensor_open_attempts = 0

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
            "load": 0.0, "temp": None, "fan": None, "fan_name": None,
            "fan_confidence": None, "fans": None, "power": None,
            "memory_load": None, "memory_temps": None, "dimm_count": None,
            "mem_spd_sampled": None, "mem_temp_expected": None, "is_admin": None,
            "board_rows": None, "sensor_degraded": None, "sensor_hint": None,
            "sensors_ready": False,
        })
        # 传感器不是无条件开：采集批次会另开一个 LHM Computer，两个 Computer 不能
        # 同时持有驱动句柄。启动时先只跑 psutil（占用率立刻有），等采集结束
        # （set_sensors_allowed(True)）再开 LHM —— 卡片数字不再等整轮采集。
        if _SENSORS_ALLOWED:
            self._open_sensors()

        tick = 0
        cached = {"temp": None, "fan": None, "fan_name": None,
                  "fan_confidence": None, "fans": None, "power": None,
                  "board_rows": None, "memory_temps": None, "dimm_count": None,
                  "mem_spd_sampled": None, "mem_temp_expected": None,
                  "is_admin": None, "sensor_degraded": None, "sensor_hint": None,
                  "gpu_name": None, "gpu_load": None, "gpu_temp": None,
                  "gpu_fan": None, "gpu_vram_pct": None,
                  "gpu_discrete": None, "gpu_load_source": None,
                  "storage_disks": None}
        while not self.isInterruptionRequested():
            load = None
            memory_load = None
            try:
                load = psutil.cpu_percent(interval=None)
                memory_load = psutil.virtual_memory().percent
            except Exception:
                pass

            if (self._session is None and _SENSORS_ALLOWED
                    and self._sensor_open_attempts < 2):
                # 之前因为采集批次占用而推迟了开传感器，现在补上；
                # 失败只重试一次，避免每帧都去撞一次昂贵的失败路径
                self._open_sensors()

            if tick % self._sensor_every == 0 and self._session is not None:
                fresh = self._read_sensors() or {}
                for key in cached:
                    if fresh.get(key) is not None:
                        cached[key] = fresh[key]
                # 首帧温度出来之后再补开 memory 组（DIMM SPD 要 4.6s），
                # 避免它把首帧 CPU 温度拖慢；补开期间这一帧会卡几秒，曲线照常。
                if self._memory_pending and fresh.get("temp") is not None:
                    self._reopen_with_memory()

            payload = {
                "load": load,
                "temp": cached.get("temp"),
                "fan": cached.get("fan"),
                "fan_name": cached.get("fan_name"),
                "fan_confidence": cached.get("fan_confidence"),
                "fans": cached.get("fans"),
                "board_rows": cached.get("board_rows"),
                "power": cached.get("power"),
                "memory_load": memory_load,
                "memory_temps": cached.get("memory_temps"),
                "dimm_count": cached.get("dimm_count"),
                "mem_spd_sampled": cached.get("mem_spd_sampled"),
                "mem_temp_expected": cached.get("mem_temp_expected"),
                "is_admin": cached.get("is_admin"),
                "sensor_degraded": cached.get("sensor_degraded"),
                "sensor_hint": cached.get("sensor_hint"),
                "gpu_name": cached.get("gpu_name"),
                "gpu_load": cached.get("gpu_load"),
                "gpu_temp": cached.get("gpu_temp"),
                "gpu_fan": cached.get("gpu_fan"),
                "gpu_vram_pct": cached.get("gpu_vram_pct"),
                "gpu_discrete": cached.get("gpu_discrete"),
                "gpu_load_source": cached.get("gpu_load_source"),
                "storage_disks": cached.get("storage_disks"),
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
        """请求停止并等待线程收尾（含关闭 LHM 会话）。

        等待上限给到 8 秒：线程可能正卡在补开 memory 组（Open 约 4.6s）里，
        3 秒等不到它结束，下一次 ``start()`` 就会被 Qt 静默忽略。
        """
        self.requestInterruption()
        if self.isRunning():
            self.wait(8000)
        self._close_sensors()

    # ------------------------------------------------------------ 传感器

    @staticmethod
    def _ensure_driver() -> None:
        """确保 PawnIO 驱动可用（首次启动静默安装）。

        放在采样线程里做，不阻塞首帧：安装器解压 + 执行约 1~3 秒，
        期间界面照常显示 psutil 的负载曲线。
        """
        try:
            from utils.lhm import driver_install

            status = driver_install.ensure_installed()
            if status not in ("already", "installed"):
                logger.info("PawnIO 驱动状态: %s（温度类传感器可能不可用）", status)
        except Exception:  # pragma: no cover - 驱动问题不能拖垮采样线程
            logger.debug("PawnIO 驱动检查/安装失败", exc_info=True)

    def _open_sensors(self, groups: tuple[str, ...] = ("cpu", "motherboard", "gpu")) -> None:
        self._sensor_open_attempts += 1
        try:
            from utils.lhm.session import LhmSession

            # 驱动必须在打开 LHM 会话之前就位，否则温度/风扇/DIMM 全是 null
            self._ensure_driver()

            # 配置只读一次（Settings() 每次实例化都会重读 YAML）
            settings = self._load_settings()

            # 首帧只开 cpu + motherboard + gpu：memory（DIMM SPD）Open 要 4.6 秒，
            # storage 的 Accept/枚举也不便宜，都会把首帧拖慢、甚至让 Open 失败。
            # 这两组在首帧温度出来之后再补开（见 _reopen_with_memory）。
            session = LhmSession(enable_sensors=True, sensor_groups=tuple(groups))
            if not session.available:
                self.sensor_error.emit(session.error or "传感器不可用")
                session.close()
                return
            if not session.is_admin:
                # 非管理员能开的组很少，仍保留实例但不会有温度
                self.sensor_error.emit("需要管理员权限才能读取 CPU 温度与风扇")
            self._session = session
            self._picker = self._build_picker(settings)
            # 是否要补开 memory 组：配置 lhm.memory_spd（默认 true，0.9.3）
            self._memory_pending = self._want_memory(settings)
        except Exception as exc:  # pragma: no cover - 取决于运行环境
            logger.debug("打开实时传感器失败: %s", exc)
            self.sensor_error.emit(str(exc))

    @staticmethod
    def _want_memory(settings=None) -> bool:
        """要不要开 memory 组（DIMM 温度/时序）。失败按「要」处理。"""
        try:
            if settings is None:
                settings = LiveCpuWorker._load_settings()
            return bool(settings.lhm_memory_spd()) if settings is not None else True
        except Exception:  # pragma: no cover
            return True

    def _reopen_with_memory(self) -> None:
        """关掉当前会话，连 storage / memory 组一起重开（首帧温度已经给过界面了）。

        LHM 的硬件组开关必须在 ``Open()`` 之前定好，运行中改 flag 不会补枚举
        硬件，所以只能重开一个 Computer。重开期间本线程会卡几秒（memory 组
        Open 约 4.6s），界面仍会收到 psutil 的负载帧。

        **必须逐级降级**：某一组导致 Open 失败时，绝不能把 ``_session`` 留成
        ``None`` —— 那样 CPU/GPU 的温度风扇会一起消失（0.9.3 踩过）。
        """
        self._memory_pending = False
        if self.isInterruptionRequested():
            return  # 已经在收尾，别再开一个 Computer
        try:
            from utils.lhm.session import LhmSession
        except Exception:  # pragma: no cover
            return

        base = ("cpu", "motherboard", "gpu")
        attempts = (
            base + ("storage", "memory"),
            base + ("memory",),
            base + ("storage",),
            base,
        )
        old, self._session = self._session, None
        if old is not None:
            try:
                old.close()
            except Exception:  # pragma: no cover
                pass

        for groups in attempts:
            if self.isInterruptionRequested():
                return
            try:
                session = LhmSession(enable_sensors=True, sensor_groups=groups)
            except Exception:  # pragma: no cover
                logger.debug("重开会话异常 groups=%s", groups, exc_info=True)
                continue
            if session.available:
                self._session = session
                logger.info("已重开传感器会话 groups=%s", groups)
                return
            logger.info("重开会话失败 groups=%s: %s", groups, session.error)
            try:
                session.close()
            except Exception:  # pragma: no cover
                pass
        logger.warning("所有组组合都打不开传感器，实时读数不可用")

    @staticmethod
    def _live_groups(settings=None) -> tuple[str, ...]:
        """一次性开齐的组列表（**仅供测试/诊断**）。

        实时采样不用它：现在固定先开 ``cpu + motherboard``，首帧温度出来后再
        补开 ``memory``（见 :meth:`_reopen_with_memory`），这样首帧不被
        DIMM SPD 的 4.6 秒拖慢，内存温度稍后也能显示。
        """
        groups = ["cpu", "motherboard", "gpu"]
        try:
            if settings is None:
                settings = LiveCpuWorker._load_settings()
            if settings is not None and settings.lhm_memory_spd():
                groups.append("memory")
        except Exception:  # pragma: no cover - 配置读取失败按不开处理
            pass
        return tuple(groups)

    @staticmethod
    def _load_settings():
        """读一次配置（采样线程里用，不在启动首帧做）。失败返回 ``None``。"""
        try:
            from config.settings import Settings

            return Settings()
        except Exception:  # pragma: no cover - 配置异常不应影响采样
            return None

    @staticmethod
    def _build_picker(settings=None):
        """CPU 风扇判定器（可能被 config.yaml 的 fan_mapping 覆盖）。

        配置读取放在线程里这一刻才做："启动首帧"不碰 YAML、不碰文件系统。
        """
        try:
            from utils.lhm.fan_pick import FanPicker

            if settings is None:
                settings = LiveCpuWorker._load_settings()
            mapping = settings.fan_mapping() if settings is not None else {}
            return FanPicker(mapping=mapping)
        except Exception as exc:  # pragma: no cover - 配置异常不应影响采样
            logger.debug("风扇判定器初始化失败，改用默认规则: %s", exc)
            from utils.lhm.fan_pick import FanPicker

            return FanPicker()

    def _sensor_hint(self) -> str:
        """读不到温度时给界面的一句话原因；结果缓存 10 秒。

        ``driver_status.sensor_hint()`` 要读注册表 + 查 SCM 服务状态，
        虽然都是毫秒级，但没必要每个传感器帧都查一遍。
        """
        now = time.monotonic()
        cached = getattr(self, "_hint_cache", None)
        if cached is not None and now - cached[0] < HINT_CACHE_S:
            return cached[1]
        try:
            from utils.lhm import driver_status

            hint = driver_status.sensor_hint()
        except Exception:  # pragma: no cover
            hint = "温度传感器不可读"
        self._hint_cache = (now, hint)
        return hint

    def _read_sensors(self) -> dict | None:
        if self._session is None:
            return None
        try:
            # 低开销刷新：传感器值直接读缓存（约 2.4ms/帧），
            # 只有当某根硬件的读数超过 1 秒才真正 Accept 一次（约 60ms）。
            # 这样温度/负载不会读旧值，也不会每次都让驱动重新采样。
            snapshot = self._session.refresh_values_for(
                LIVE_CATEGORIES, max_age_s=SENSOR_MAX_AGE_S
            )
        except Exception:
            return None
        if snapshot is None or not getattr(snapshot, "available", False):
            return None

        # 存储单独一条节奏：Accept 是几类里最贵的（机械盘实测 144.7ms），
        # 所以每 STORAGE_MAX_AGE_S 才真 Accept 一次，其余帧只读缓存值。
        disks = []
        try:
            storage_snapshot = self._session.refresh_values_for(
                ("storage",), max_age_s=STORAGE_MAX_AGE_S
            )
            from utils.lhm import storage_live

            disks = storage_live.extract_storage_live(storage_snapshot)
        except Exception:  # pragma: no cover - 存储读不到不影响其它卡片
            disks = []

        from utils.lhm import fan_pick, memory_info

        # 风扇与主板温度复用同一张快照（不额外 Accept、不额外开组）
        fans = []
        decision = {"rpm": None, "name": None, "confidence": None}
        board_rows: list[tuple[str, str]] = []
        if self._picker is not None:
            fans = self._picker.observe(snapshot)
            decision = self._picker.decide()
            board_rows = fan_pick.fan_rows(fans) + fan_pick.temperature_rows(snapshot)

        temp = snapshot.first_value("cpu", "Temperature", "CPU Package")
        power = snapshot.first_value("cpu", "Power", "CPU Package")
        hint = self._sensor_hint()
        if temp is None and decision.get("rpm") is None and power is not None:
            # 只有功耗、没有温度与风扇：典型是「没装 PawnIO 驱动」或
            # 「主板传感器不可读」。CPU 负载同理由 LHM 提供时也会显示 0%，
            # 这时改用 psutil（上面已经算好的 ``load``）更诚实。
            self._sensor_degraded = True
        else:
            self._sensor_degraded = False

        return {
            "temp": temp,
            "sensor_degraded": getattr(self, "_sensor_degraded", False),
            "sensor_hint": hint,
            # 只有判定出"哪一路是 CPU 风扇"时才上报转速，否则保持 None
            "fan": decision.get("rpm"),
            "fan_name": decision.get("name"),
            "fan_confidence": decision.get("confidence"),
            "fans": fans,
            "board_rows": board_rows,
            "power": power,
            # 有几根报几根；一根都没有就是空列表
            "memory_temps": memory_info.extract_dimm_temps(snapshot),
            # SPD 里认识的 DIMM 条数：用来区分「没权限读」和「这内存没温度传感器」
            "dimm_count": memory_info.count_dimm_nodes(snapshot),
            # 是否真的开了 memory 组（否则 dimm_count=0 不代表没内存条）
            "mem_spd_sampled": "memory" in (self._session.sensor_groups if self._session else ()),
            "mem_temp_expected": memory_info.has_dimm_temperature_sensor(snapshot),
            "is_admin": bool(getattr(self._session, "is_admin", False)),
            # 显卡实时读数（占用 / 温度 / 风扇 / 显存百分比）；没有独显时全为 None
            **self._gpu_payload(snapshot),
            # 每块物理盘的读数（活动率 / 读写速率 / 温度）；选哪块由界面决定
            "storage_disks": disks,
        }

    @staticmethod
    def _gpu_payload(snapshot) -> dict:
        """显卡读数；没有可用节点时给一份全 None，界面按「无实时数据」处理。"""
        from utils.lhm import gpu_live

        data = gpu_live.extract_gpu_live(snapshot) or {}
        return {
            "gpu_name": data.get("name"),
            "gpu_discrete": data.get("discrete"),
            "gpu_load": data.get("load"),
            "gpu_load_source": data.get("load_source"),
            "gpu_temp": data.get("temp"),
            "gpu_fan": data.get("fan"),
            "gpu_vram_pct": data.get("vram_pct"),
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

#: 允许采样线程打开 LHM 传感器吗。采集批次会另开一个 Computer（两个 Computer
#: 不能同时持有 PawnIO 句柄），所以采集期间要置 False —— 线程继续跑 psutil，
#: 占用率曲线照常有，只是温度/风扇等采集结束后再补。
_SENSORS_ALLOWED = True


def set_sensors_allowed(allowed: bool) -> None:
    """开/关「允许打开 LHM 传感器」的闸门（线程本身不受影响）。"""
    global _SENSORS_ALLOWED
    _SENSORS_ALLOWED = bool(allowed)
    if _SENSORS_ALLOWED and _worker is not None:
        # 允许后给一次重新尝试的机会
        _worker._sensor_open_attempts = 0


def has_open_session() -> bool:
    """采样线程当前是否持有 LHM 会话（采集前需要知道要不要停线程）。"""
    return _worker is not None and _worker._session is not None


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
    """启动采样线程（已运行则直接返回）。

    上一轮若已被要求停止但还没收尾（例如正卡在补开 memory 组的 4.6s 里），
    必须**等它真正结束**再 start —— QThread 运行中再调 ``start()`` 会被静默
    忽略，结果就是刷新之后卡片再也没数据（0.9.3 修的 bug）。
    """
    instance = worker()
    instance._interval_ms = max(250, int(interval_ms))
    instance._sensor_every = max(1, int(sensor_every))
    if instance.isRunning():
        if instance.isInterruptionRequested():
            instance.wait(8000)
        if instance.isRunning():
            logger.warning("采样线程仍在运行，本次不重启")
            return instance
    instance._sensor_open_attempts = 0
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
