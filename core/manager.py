"""
core/manager.py - CollectorManager 采集调度中心
"""
import time
from dataclasses import dataclass, field
from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError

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
        from utils.lhm import provider

        settings = settings or Settings()
        if not settings.is_lhm_enabled():
            return provider.LhmBatch(False)
        groups = categories or settings.lhm_groups()
        sensor_groups = settings.lhm_sensor_groups()
        if settings.lhm_memory_spd() and "memory" not in sensor_groups:
            # DIMM SPD 很慢（本机约 2.3s），只在配置显式开启时才加入
            sensor_groups = list(sensor_groups) + ["memory"]
        batch = provider.open_batch(
            groups,
            enable_sensors=_needs_sensors(categories) if enable_sensors is None else enable_sensors,
            sensor_groups=sensor_groups,
        )
        if not provider.is_active():
            logger.debug("LHM 会话不可用: %s", provider.error() or "未开启")
        return batch
    except Exception:
        logger.exception("初始化 LHM 会话失败，回退 WMI")
        from utils.lhm import provider

        return provider.LhmBatch(False)

# 模块级共享线程池（进程内复用，避免每次采集新建线程）。
# 注意：Python 3.9+ 的 ThreadPoolExecutor 工作线程是非 daemon 的，
# 解释器正常退出时会 join 全部线程。极端情况下若某个 WMI COM 调用
# 无限阻塞，可能延迟进程退出（本模块的采集等待已有整体超时兜底，
# 只是放弃等待后该工作线程仍在后台占用）。GUI 强制结束进程不受影响。
_executor: ThreadPoolExecutor | None = None


def _get_shared_executor(max_workers: int) -> ThreadPoolExecutor:
    """获取全局共享线程池（首次创建后复用）"""
    global _executor
    if _executor is None:
        _executor = ThreadPoolExecutor(
            max_workers=max_workers, thread_name_prefix="hwinfo-collect"
        )
    return _executor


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

        executor = _get_shared_executor(len(targets))
        future_map = {
            executor.submit(_run_collector, collector): collector
            for collector in targets
        }

        handled: set[str] = set()
        overall_timeout = self.TIMEOUT + self.GRACE

        try:
            # as_completed 的 timeout 是整体兜底：WMI COM 调用可能无限阻塞，
            # 超时后放弃等待，未完成模块由外层 except 标记为超时。
            # 注意：as_completed 只产出已完成的 future，
            # 因此 future.result() 不会超时，无需再传 timeout。
            for future in as_completed(future_map, timeout=overall_timeout):
                collector = future_map[future]
                if collector.name in handled:
                    continue
                handled.add(collector.name)
                _consume(future, collector)
        except FuturesTimeoutError:
            logger.error(
                "并行采集整体超时(%ss)，未完成模块标记为超时", overall_timeout
            )

            # 先回收恰好完成但尚未被 as_completed 消费的 future，
            # 避免把成功/已失败模块再次标记为超时。
            for future, collector in future_map.items():
                if collector.name in handled:
                    continue
                if future.done() and not future.cancelled():
                    handled.add(collector.name)
                    _consume(future, collector)

            # 取消尚未开始的任务，减少线程池占用
            for future in future_map:
                if not future.done():
                    future.cancel()

            # 剩余未完成的才标记为超时
            for _future, collector in future_map.items():
                if collector.name in handled:
                    continue
                handled.add(collector.name)
                result.errors.append({"模块": collector.name, "错误": "采集超时"})
                result.timings[collector.name] = self.TIMEOUT
                _notify(collector.name, None, float(self.TIMEOUT))

    def _collect_sequential(self, targets: list[BaseCollector], result: CollectResult,
                            on_category: callable = None) -> None:
        """顺序采集（GUI 使用：逐类读取、完成一类即回调）"""
        from utils import startup_trace

        for collector in targets:
            t0 = time.perf_counter()
            startup_trace.mark("COLLECTOR", f"{collector.name} 开始（顺序）")
            try:
                data = collector.collect()
                startup_trace.mark(
                    "COLLECTOR",
                    f"{collector.name} 完成 {round(time.perf_counter() - t0, 3)}s",
                )
                elapsed = round(time.perf_counter() - t0, 3)
                result.data[collector.name] = data
                result.timings[collector.name] = elapsed
                if on_category:
                    on_category(collector.name, data, elapsed)
            except CollectorError as e:
                result.errors.append({"模块": collector.name, "错误": str(e)})
                result.timings[collector.name] = round(time.perf_counter() - t0, 3)
                logger.warning("模块 %s 采集失败: %s", collector.name, e)
                if on_category:
                    on_category(collector.name, None, result.timings[collector.name])
            except Exception as e:
                result.errors.append({"模块": collector.name, "错误": f"未知错误: {e}"})
                result.timings[collector.name] = round(time.perf_counter() - t0, 3)
                logger.exception("模块 %s 采集异常", collector.name)
                if on_category:
                    on_category(collector.name, None, result.timings[collector.name])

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
