"""
core/manager.py - CollectorManager 采集调度中心
"""
import time
import threading
from dataclasses import dataclass, field
from concurrent.futures import Future, wait as futures_wait, TimeoutError as FuturesTimeoutError

from core.base import BaseCollector, CollectorError
from utils.logger import get_logger

logger = get_logger(__name__)

# 这些类别需要 LHM 的**传感器**（实时读数），不能只读 SMBIOS。
# 本机实测：全组开传感器 open≈254ms + refresh≈83ms；只读 SMBIOS 约 209ms。
SENSOR_CATEGORIES = frozenset({"gpu", "sensors"})


def _needs_sensors(categories: list[str] | None) -> bool:
    """本次采集是否需要开启 LHM 传感器。

    ``categories is None`` 表示采集全部类别，因此也需要。
    """
    if categories is None:
        return True
    return bool(SENSOR_CATEGORIES & set(categories))


def _lhm_batch(categories: list[str] | None, enable_sensors: bool | None = None,
               settings=None):
    """按配置开启 LHM 共享会话批次。

    LHM 的 ``Open()`` 很贵（本机管理员模式约 4 秒），必须整批复用一个会话，
    不能由各 collector 各自打开。配置关闭或加载失败时退化为空操作，
    各 collector 自行回退 WMI。

    ``settings`` 由调用方传入（CLI 的 ``--config`` / GUI 的采集线程），
    **不再在这里自己 ``new Settings()``** —— 否则 ``--config`` 指定的文件对 LHM 段
    （``lhm.enabled/groups/sensor_groups/memory_spd/fan_mapping``）完全无效
    （第三轮审查实测）。
    """
    try:
        from config.settings import Settings
        from utils.lhm import exclusive, provider

        settings = settings or Settings()
        if not settings.is_lhm_enabled():
            return provider.LhmBatch(False)
        groups = categories or settings.lhm_groups()
        sensor_groups = settings.lhm_sensor_groups()
        if settings.lhm_memory_spd() and "memory" not in sensor_groups:
            # DIMM SPD 很慢（本机约 2.3s），只在配置显式开启时才加入
            sensor_groups = list(sensor_groups) + ["memory"]
        # 等实时采样线程让出会话（最多 3s；这里跑在采集线程里，不阻塞界面）。
        # 以前只靠「先发停止请求再起批次」的时序约定，实际有最长约 1.1s 的重叠窗口
        # （第三轮审查），两个 Computer 同时持有驱动句柄。
        if not exclusive.acquire(3.0):
            logger.warning("实时采样线程 3s 内没有让出 LHM 会话，继续打开批次（可能短暂双持）")
        batch = provider.open_batch(
            groups,
            enable_sensors=_needs_sensors(categories) if enable_sensors is None else enable_sensors,
            sensor_groups=sensor_groups,
        )
        if not provider.is_active():
            logger.debug("LHM 会话不可用: %s", provider.error() or "未开启")
        return _GatedBatch(batch)
    except Exception:
        logger.exception("初始化 LHM 会话失败，回退 WMI")
        from utils.lhm import provider

        return provider.LhmBatch(False)


class _GatedBatch:
    """批次句柄 + 互斥闸门：退出时先关批次，再把闸门还回去。"""

    __slots__ = ("_batch",)

    def __init__(self, batch):
        self._batch = batch

    def __enter__(self):
        return self._batch.__enter__()

    def __exit__(self, *exc_info):
        try:
            return self._batch.__exit__(*exc_info)
        finally:
            try:
                from utils.lhm import exclusive

                exclusive.release()
            except Exception:  # pragma: no cover
                logger.debug("释放 LHM 会话闸门失败", exc_info=True)


def _run_in_daemon_thread(fn, *args) -> Future:
    """在 daemon 线程里执行 ``fn(*args)``，返回 :class:`Future`。

    **为什么不用 ThreadPoolExecutor**（第三轮审查实测）：

    - ``max_workers`` 由首次 submit 决定，之后类别变多也不扩容
      （先采 2 个再采 4 个：1.12s，应约 0.5s）；
    - 线程非 daemon：一次 WMI 挂死会让进程在解释器退出时 join 卡住
      （实测 ``sleep(120)`` 的采集器超时后，进程 60s 仍存活）；
    - 超时后旧 worker 永久占用池容量，累积两次后所有刷新都排队超时。

    每轮新开线程的代价可以忽略：worker 结束时已经 ``cleanup_com()``，
    线程本地的 WMI 连接本来就是每次重建的。
    """
    future: Future = Future()

    def _runner() -> None:
        try:
            future.set_result(fn(*args))
        except BaseException as exc:  # noqa: BLE001 - 交给调度层分类处理
            future.set_exception(exc)

    threading.Thread(target=_runner, name="hwinfo-collect", daemon=True).start()
    return future


@dataclass
class CollectResult:
    """采集结果汇总"""
    data: dict = field(default_factory=dict)          # {"cpu": {...}, "gpu": {...}}
    errors: list[dict] = field(default_factory=list)  # [{"模块": "cpu", "错误": "..."}]
    warnings: list[str] = field(default_factory=list)  # ["磁盘SMART需管理员权限"]
    # 带模块名的警告，给 GUI 详情页按类别过滤用。``warnings`` 保持字符串列表，
    # CLI 终端输出与 JSON 导出的形状不变（0.9.3 之后审查修复）。
    warning_entries: list[dict] = field(default_factory=list)  # [{"模块": "storage", "警告": "..."}]
    elapsed_seconds: float = 0.0                      # 总耗时
    timings: dict = field(default_factory=dict)       # {"cpu": 0.35, "gpu": 1.2} 每模块耗时
    lhm: dict = field(default_factory=dict)           # LHM 批次诊断（来源/权限/耗时）


class CollectorManager:
    """采集调度中心"""

    TIMEOUT = 10  # 单模块超时秒数
    GRACE = 5     # 并行整体超时的宽限秒数（TIMEOUT + GRACE）

    def __init__(self):
        self._collectors: dict[str, BaseCollector] = {}

    def register(self, collector: BaseCollector) -> None:
        """注册一个 Collector 实例"""
        self._collectors[collector.name] = collector

    def collect(
        self,
        categories: list[str] | None = None,
        exclude: list[str] | None = None,
        parallel: bool = True,
        on_category: callable = None,
        lhm_sensors: bool | None = None,
        settings=None,
    ) -> CollectResult:
        """
        执行采集。

        Args:
            categories: 要采集的类别列表。None 表示全部。
            exclude: 要排除的类别列表。
            parallel: 是否并行采集。
            on_category: 可选进度回调，每完成一个类别就调用一次，
                         签名为 (name, data | None, elapsed_seconds)。
                         data 为 None 表示该类别采集失败。GUI 用它做渐进填充。
            settings: 可选的 ``config.settings.Settings`` 实例，透传给 LHM 批次，
                      让 ``--config`` 对 LHM 段也生效；None 时用默认配置。

        Returns:
            CollectResult 包含数据、错误、警告、耗时。
        """
        start = time.perf_counter()

        # 筛选要执行的 collectors
        targets = self._filter_collectors(categories, exclude)

        result = CollectResult()

        if not targets:
            result.elapsed_seconds = round(time.perf_counter() - start, 2)
            return result

        # 整批采集共用一个 LHM 会话：Open 昂贵，且 Computer 不支持并发。
        # ``lhm_sensors=False``：启动时的首轮采集用它，让总览的实时采样线程
        # 能**同时**持有带传感器的 Computer（两个都开传感器的 Computer 不能共存）。
        with _lhm_batch(categories, enable_sensors=lhm_sensors, settings=settings):
            if parallel and len(targets) > 1:
                self._collect_parallel(targets, result, on_category)
            else:
                self._collect_sequential(targets, result, on_category)
            # 在批次内取诊断：关闭后会话状态会被清空
            try:
                from utils.lhm import provider

                result.lhm = provider.diagnostics()
            except Exception:
                logger.debug("读取 LHM 诊断失败", exc_info=True)

        # 从各模块数据中提取 _警告
        for name, data in result.data.items():
            if isinstance(data, dict) and "_警告" in data:
                warnings = data.pop("_警告")
                if isinstance(warnings, list):
                    result.warnings.extend(warnings)
                    items = warnings
                elif isinstance(warnings, str):
                    result.warnings.append(warnings)
                    items = [warnings]
                else:
                    items = []
                for item in items:
                    if item:
                        result.warning_entries.append({"模块": name, "警告": item})

        result.elapsed_seconds = round(time.perf_counter() - start, 2)
        return result

    def _collect_parallel(self, targets: list[BaseCollector], result: CollectResult,
                          on_category: callable = None) -> None:
        """并行采集"""
        def _notify(name: str, data: dict | None, elapsed: float) -> None:
            """调用进度回调；回调异常不应中断整个采集。"""
            if not on_category:
                return
            try:
                on_category(name, data, elapsed)
            except Exception:
                logger.exception("进度回调异常（模块 %s）", name)

        def _run_collector(
            collector: BaseCollector,
        ) -> tuple[dict | None, float, Exception | None]:
            """在工作线程中执行采集，完成后清理 COM。

            异常也带回耗时，避免失败模块在 timings 中恒为 0。
            """
            t0 = time.perf_counter()
            try:
                from utils import startup_trace

                startup_trace.mark("COLLECTOR", f"{collector.name} 开始（并行）")
                data = collector.collect()
                startup_trace.mark(
                    "COLLECTOR",
                    f"{collector.name} 完成 {round(time.perf_counter() - t0, 3)}s",
                )
                return data, round(time.perf_counter() - t0, 3), None
            except Exception as e:  # noqa: BLE001 - 交给调度层分类处理
                return None, round(time.perf_counter() - t0, 3), e
            finally:
                try:
                    from utils.wmi_helper import cleanup_com
                    cleanup_com()
                except Exception:
                    pass

        def _consume(future, collector: BaseCollector) -> None:
            """消费一个已完成的 future（成功/失败都记录耗时与回调）。"""
            try:
                data, elapsed, exc = future.result()
            except Exception as e:  # future 自身异常（极少）
                data, elapsed, exc = None, 0.0, e

            result.timings[collector.name] = elapsed

            if exc is None:
                result.data[collector.name] = data
                _notify(collector.name, data, elapsed)
            elif isinstance(exc, CollectorError):
                result.errors.append({"模块": collector.name, "错误": str(exc)})
                logger.warning("模块 %s 采集失败: %s", collector.name, exc)
                _notify(collector.name, None, elapsed)
            else:
                result.errors.append(
                    {"模块": collector.name, "错误": f"未知错误: {exc}"}
                )
                logger.error(
                    "模块 %s 采集异常: %s",
                    collector.name,
                    exc,
                    exc_info=(type(exc), exc, exc.__traceback__),
                )
                _notify(collector.name, None, elapsed)

        future_map = {
            _run_in_daemon_thread(_run_collector, collector): collector
            for collector in targets
        }

        handled: set[str] = set()
        overall_timeout = self.TIMEOUT + self.GRACE

        # 整体兜底超时：WMI COM 调用可能无限阻塞，超时后放弃等待，
        # 未完成的模块标记为超时（线程是 daemon，不会拖住进程退出）。
        done, not_done = futures_wait(list(future_map), timeout=overall_timeout)
        for future in done:
            collector = future_map[future]
            if collector.name in handled:
                continue
            handled.add(collector.name)
            _consume(future, collector)

        if not_done:
            logger.error(
                "并行采集整体超时(%ss)，未完成模块标记为超时", overall_timeout
            )
            for future in not_done:
                collector = future_map[future]
                if collector.name in handled:
                    continue
                handled.add(collector.name)
                result.errors.append({"模块": collector.name, "错误": "采集超时"})
                result.timings[collector.name] = self.TIMEOUT
                _notify(collector.name, None, float(self.TIMEOUT))

    def _collect_sequential(self, targets: list[BaseCollector], result: CollectResult,
                            on_category: callable = None) -> None:
        """顺序采集（逐类读取、完成一类即回调），**带单模块超时**。

        以前顺序路径直接在调用线程里跑 ``collector.collect()``：既没有超时
        （WMI 卡死 = 整轮卡死，``collect.timeout`` 在这条路径上静默失效），
        也不清理 COM（实测进程退出时打印 ``Win32 exception occurred releasing
        IUnknown``）。现在每类跑在一个 daemon 线程里，超时后放弃等待继续下一类。
        """
        from utils import startup_trace

        def _run_one(collector: BaseCollector):
            try:
                return collector.collect(), None
            except Exception as exc:  # noqa: BLE001 - 交给调度层分类处理
                return None, exc
            finally:
                try:
                    from utils.wmi_helper import cleanup_com

                    cleanup_com()
                except Exception:
                    pass

        for collector in targets:
            t0 = time.perf_counter()
            startup_trace.mark("COLLECTOR", f"{collector.name} 开始（顺序）")
            future = _run_in_daemon_thread(_run_one, collector)
            try:
                data, exc = future.result(timeout=self.TIMEOUT)
            except FuturesTimeoutError:
                result.errors.append(
                    {"模块": collector.name, "错误": f"采集超时（>{self.TIMEOUT}s）"}
                )
                result.timings[collector.name] = float(self.TIMEOUT)
                logger.error("模块 %s 采集超时(%ss)", collector.name, self.TIMEOUT)
                if on_category:
                    on_category(collector.name, None, float(self.TIMEOUT))
                continue

            elapsed = round(time.perf_counter() - t0, 3)
            result.timings[collector.name] = elapsed
            if exc is None:
                startup_trace.mark("COLLECTOR", f"{collector.name} 完成 {elapsed}s")
                result.data[collector.name] = data
                if on_category:
                    on_category(collector.name, data, elapsed)
            elif isinstance(exc, CollectorError):
                result.errors.append({"模块": collector.name, "错误": str(exc)})
                logger.warning("模块 %s 采集失败: %s", collector.name, exc)
                if on_category:
                    on_category(collector.name, None, elapsed)
            else:
                result.errors.append({"模块": collector.name, "错误": f"未知错误: {exc}"})
                logger.error(
                    "模块 %s 采集异常: %s",
                    collector.name,
                    exc,
                    exc_info=(type(exc), exc, exc.__traceback__),
                )
                if on_category:
                    on_category(collector.name, None, elapsed)

    def _filter_collectors(
        self,
        categories: list[str] | None,
        exclude: list[str] | None,
    ) -> list[BaseCollector]:
        """根据类别和排除列表筛选 Collector"""
        collectors = list(self._collectors.values())

        # 按类别筛选
        if categories:
            collectors = [c for c in collectors if c.name in categories]

        # 排除
        if exclude:
            collectors = [c for c in collectors if c.name not in exclude]

        # 按 order 排序
        return sorted(collectors, key=lambda c: c.order)

    def list_collectors(self) -> list[dict]:
        """返回所有已注册 Collector 的 name 和 label"""
        return [
            {"name": c.name, "label": c.label, "order": c.order}
            for c in sorted(self._collectors.values(), key=lambda x: x.order)
        ]
