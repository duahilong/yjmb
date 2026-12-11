"""
utils/lhm/session.py - Computer 生命周期与快照

LHM 的 ``Computer`` 持有内核驱动句柄，进程内只应有一个实例，且
``Open()`` / ``Close()`` 必须成对出现。所有访问都串行化：LHM 内部不是
线程安全的，两个线程同时 ``Accept(visitor)`` 会读到互相撕裂的值。

用法::

    with LhmSession(categories=("cpu", "gpu")) as session:
        snap = session.refresh()
        for hw in snap.hardware:
            ...
"""
from __future__ import annotations

import math
import threading
import time

from utils.lhm import loader
from utils.lhm.sensor_types import category_for_hardware, default_unit

_LOCK = threading.RLock()


def _is_admin() -> bool:
    """当前进程是否提权运行"""
    try:
        import ctypes

        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def _number(value):
    """把 .NET 可空 float 归一化为 Python float / None。

    LHM 用 null 与 NaN 都表示「这项读不到」，两者统一成 None，
    避免上层把 NaN 当成有效值参与计算。
    """
    if value is None:
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(result) or math.isinf(result):
        return None
    return round(result, 3)


class LhmSession:
    """一次 LHM 采集会话。构造失败不抛异常，``available`` 为 False。

    ``enable_sensors=False``（默认）时**不开启任何硬件组**：SMBIOS 静态信息
    在 ``Open()`` 阶段就已读到，而更新硬件树（``Accept``）动辄几百毫秒，
    当前采集流程一个传感器都不用，开了纯属浪费。
    后续做传感器展示时传 ``enable_sensors=True``。
    """

    def __init__(
        self,
        categories=("cpu", "motherboard", "memory", "gpu", "storage"),
        enable_sensors: bool = False,
        sensor_groups=None,
    ):
        self.available = False
        self.error = ""
        self.is_admin = False
        self.open_ms = 0.0
        self.update_ms = 0.0
        self.sensors_enabled = bool(enable_sensors)
        self._computer = None
        self._visitor = None
        self._runtime = None
        self._categories = tuple(dict.fromkeys(categories)) if enable_sensors else ()
        # 传感器实际开启的组：默认只有 gpu。本机实测（管理员）cpu 458ms、
        # motherboard 147ms、gpu 171ms、storage 133ms、memory 2332ms。
        self._sensor_groups = (
            tuple(dict.fromkeys(sensor_groups)) if sensor_groups else self._categories
        )
        # 每根硬件最近一次真正 Accept 的时间（供 refresh_values 判断新鲜度）
        self._updated_at: dict[str, float] = {}
        # 传感器骨架缓存：Identifier -> (数量, [骨架...])，供 _dump_fast 复用
        self._sensor_meta: dict[str, tuple[int, list[dict]]] = {}
        self._open()

    @property
    def sensor_groups(self) -> tuple:
        """传感器实际开启的组（公开只读，供界面判断“数据到底采没采”）。"""
        return self._sensor_groups if self.sensors_enabled else ()

    # ------------------------------------------------------------ lifecycle

    def _open(self) -> None:
        runtime = loader.get_runtime()
        self._runtime = runtime
        if not runtime.available:
            self.error = runtime.error
            return

        self.is_admin = _is_admin()
        started = time.perf_counter()
        try:
            computer = runtime.Computer()
            self._apply_flags(computer)
            computer.Open()
            # 只有启用传感器时才需要 Visitor；不用就不注册，避免无谓开销
            if self.sensors_enabled:
                self._visitor = _get_visitor(runtime)
        except Exception as exc:  # pragma: no cover - 取决于硬件与驱动
            self.error = f"打开 LHM 失败: {exc}"
            self._computer = None
            return

        self._computer = computer
        self.open_ms = round((time.perf_counter() - started) * 1000, 1)
        self.available = True

    def _apply_flags(self, computer) -> None:
        """只开启需要的硬件组，减少初始化耗时与轮询开销。

        ``enable_sensors=False`` 时全部关闭：此时唯一要的是 SMBIOS，
        开硬件组只会拖慢 ``Open()``。
        """
        from utils.lhm.sensor_types import GROUP_FLAGS

        wanted = (
            {GROUP_FLAGS[c] for c in self._sensor_groups if c in GROUP_FLAGS}
            if self.sensors_enabled
            else set()
        )
        for flag in set(GROUP_FLAGS.values()):
            try:
                setattr(computer, flag, flag in wanted)
            except Exception:
                # 老版本可能没有某个 flag，忽略即可
                pass

    def close(self) -> None:
        """释放驱动句柄。重复调用安全。"""
        computer, self._computer = self._computer, None
        if computer is None:
            return
        try:
            computer.Close()
        except Exception:
            pass
        self.available = False

    def __enter__(self) -> "LhmSession":
        return self

    def __exit__(self, *exc_info) -> None:
        self.close()

    # ------------------------------------------------------------ snapshot

    def refresh(self) -> "LhmSnapshot":
        """遍历一次硬件树并返回快照。不可用或失败时返回空快照。

        未启用传感器时直接返回空快照（不调用 ``Accept``）：
        硬件树刷新很贵，而当前位置不需要。

        **这是实时刷新最贵的路径**（实测 ``Accept`` ≈ 60ms，几乎全花在
        刷新 CPU 频率/温度/功耗与 GPU/存储 SMART 上）。只需要最新读数的
        场景（如 1Hz 监控）优先用 :meth:`refresh_values`，每帧 2.4ms。
        """
        if not self.available or self._computer is None:
            return LhmSnapshot(False, self.error or "LHM 不可用", self.is_admin)
        if not self.sensors_enabled:
            return LhmSnapshot(
                True, "未启用传感器采集", self.is_admin, open_ms=self.open_ms
            )

        with _LOCK:
            started = time.perf_counter()
            try:
                self._computer.Accept(self._visitor)
            except Exception as exc:  # pragma: no cover - 取决于硬件与驱动
                return LhmSnapshot(False, f"刷新传感器失败: {exc}", self.is_admin)
            elapsed = round((time.perf_counter() - started) * 1000, 1)
            self.update_ms = elapsed
            try:
                nodes = [self._dump(node, 0) for node in self._computer.Hardware]
            except Exception as exc:  # pragma: no cover
                return LhmSnapshot(False, f"读取硬件树失败: {exc}", self.is_admin)

            # 记下每根硬件的“读数年龄”，供后续低开销刷新复用
            now = time.perf_counter()
            self._record_timestamps(now)

        return LhmSnapshot(
            True,
            "",
            self.is_admin,
            hardware=nodes,
            open_ms=self.open_ms,
            update_ms=elapsed,
        )

    def refresh_values(self, max_age_s: float | None = None) -> "LhmSnapshot":
        """**低开销刷新**：只重新读取传感器数值，不对硬件树做 ``Accept``。

        为什么能这样：``Accept`` 的开销几乎全在“让驱动去采样”（CPU 频率/
        温度/功耗、GPU/存储 SMART），而**读取传感器值只是把缓存里的数拿出来**。
        实测（管理员、cpu+motherboard+memory，96 个传感器）：

        | 方式 | 单帧耗时 |
        |---|---|
        | ``refresh()``（每帧 Accept） | 62~81ms |
        | ``refresh_values()`` | **2.4ms** |

        ``max_age_s`` 控制“多久必须做一次真正的 Accept 才能保证数据新鲜”：
        - 有硬件的最近一次更新超过这个年龄 → 自动退化为 ``refresh()``
          （CPU 温度/负载要准，不能一直读旧值）；
        - ``None`` → 永远不自动 Accept（调用方自己控制节奏）。

        CPU 负载（``Load``）这类值在 LHM 里是按 Update 间隔计算的，
        所以实时监控建议 ``max_age_s=1.0``，即最多 1 秒一定要 Accept 一次。
        """
        if not self.available or self._computer is None:
            return LhmSnapshot(False, self.error or "LHM 不可用", self.is_admin)
        if not self.sensors_enabled:
            return LhmSnapshot(
                True, "未启用传感器采集", self.is_admin, open_ms=self.open_ms
            )
        if max_age_s is not None and self._oldest_age_s() >= max_age_s:
            return self.refresh()

        with _LOCK:
            started = time.perf_counter()
            try:
                nodes = [self._dump_fast(node, 0) for node in self._computer.Hardware]
            except Exception as exc:  # pragma: no cover
                return LhmSnapshot(False, f"读取硬件树失败: {exc}", self.is_admin)
            elapsed = round((time.perf_counter() - started) * 1000, 2)

        return LhmSnapshot(
            True,
            "",
            self.is_admin,
            hardware=nodes,
            open_ms=self.open_ms,
            update_ms=elapsed,
        )

    def _record_timestamps(self, when: float) -> None:
        """记录每根硬件最近一次真正刷新的时间。"""
        stamps = {}
        try:
            self._collect_identifiers(self._computer.Hardware, stamps, when)
        except Exception:  # pragma: no cover
            pass
        self._updated_at = stamps

    def _collect_identifiers(self, hardware, stamps: dict, when: float) -> None:
        for hw in hardware:
            try:
                stamps[str(hw.Identifier)] = when
            except Exception:
                pass
            for sub in hw.SubHardware:
                try:
                    stamps[str(sub.Identifier)] = when
                except Exception:
                    pass

    def _oldest_age_s(self) -> float:
        """最久没被真正刷新的硬件有多老了（秒）。还没刷新过时返回很大的数。"""
        if not self._updated_at:
            return 1e9
        return time.perf_counter() - min(self._updated_at.values())

    def refresh_hardware(self, predicate) -> None:
        """只对 **选中的硬件** 做一次真正刷新（Accept），其余不动。

        这是精细化提速的关键：``Accept`` 的 60~110ms 几乎全花在 CPU 频率/
        温度和存储 SMART 上，而实时监控只关心 CPU/主板/内存。实测各组：

        | 硬件 | 单次 Update |
        |---|---|
        | 机械硬盘 ST1000VX005 | 144.7ms |
        | 显卡 GTX 1660 SUPER | 91.7ms |
        | CPU i3-10100 | 54~74ms |
        | 主板 SuperIO / 内存 SPD | 0.1~2.6ms |

        ``predicate`` 接收 ``(name, type, identifier)``，返回是否刷新。
        """
        if not self.available or self._computer is None or not self.sensors_enabled:
            return
        with _LOCK:
            try:
                hardware = list(self._computer.Hardware)
            except Exception:
                return
            now = time.perf_counter()
            for hw in hardware:
                try:
                    name = str(hw.Name)
                    htype = str(hw.HardwareType)
                    ident = str(hw.Identifier)
                except Exception:
                    continue
                if predicate(name, htype, ident):
                    try:
                        hw.Update()
                    except Exception:
                        pass
                    self._updated_at[ident] = now
                    # Accept 会改写传感器的 Min/Max（以及可能增删传感器），
                    # 骨架缓存必须作废，否则快速路径会把旧的 min/max 一直带下去。
                    self._sensor_meta.pop(ident, None)
                    # 关键：选中的节点**必须连同子硬件一起 Update**。
                    # 主板下的 SuperIO（风扇转速 / 温度）就是子硬件，LHM 的
                    # ``hw.Update()`` 不保证会递归更新它 —— 只更新父节点的话
                    # 风扇转速会一直是旧值，波动判定（fan_pick）就永远得不出结论。
                    for sub in _iter_sub_hardware(hw):
                        self._update_sub_tree(sub, now)
                    continue
                # 未选中的：递归进去看子硬件（例如主板下的 SuperIO）
                for sub in _iter_sub_hardware(hw):
                    try:
                        sname = str(sub.Name)
                        stype = str(sub.HardwareType)
                        sident = str(sub.Identifier)
                    except Exception:
                        continue
                    if predicate(sname, stype, sident):
                        try:
                            sub.Update()
                        except Exception:
                            pass
                        self._updated_at[sident] = now
                        self._sensor_meta.pop(sident, None)
                        for nested in _iter_sub_hardware(sub):
                            self._update_sub_tree(nested, now)

    def _update_sub_tree(self, node, when: float) -> None:
        """递归 Update 一棵子硬件子树，并作废它们的骨架缓存。"""
        try:
            ident = str(node.Identifier)
        except Exception:
            return
        try:
            node.Update()
        except Exception:
            pass
        self._updated_at[ident] = when
        self._sensor_meta.pop(ident, None)
        for nested in _iter_sub_hardware(node):
            self._update_sub_tree(nested, when)

    def refresh_values_for(self, categories, max_age_s: float | None = 1.0):
        """只刷新指定类别的硬件（按 LHM 的 ``HardwareType`` 映射到类别）。

        实时监控用 ``("cpu", "motherboard", "memory")``：跳过显卡与存储。
        命中 ``max_age_s`` 的那一帧会真做一次 ``Accept``（成本取决于命中项，
        CPU 约 54~74ms），其余帧只读缓存值（约 2.4ms）。
        """
        wanted = set(categories or ())

        def _pick(name, htype, ident):
            category = category_for_hardware(htype)
            if category in wanted:
                return True
            # CPU/主板下的子硬件（SuperIO 等）跟随父类别
            return False

        if not self.available or self._computer is None or not self.sensors_enabled:
            return LhmSnapshot(False, self.error or "LHM 不可用", self.is_admin)
        if max_age_s is not None and self._target_age_s(wanted, _pick) >= max_age_s:
            self.refresh_hardware(_pick)
        return self.refresh_values(max_age_s=None)

    def _target_age_s(self, wanted: set, predicate) -> float:
        """选中硬件里最久没被刷新的那个有多老了（秒）。

        - 一个都没命中（该类别没开/没这类硬件）→ ``0.0``，这一帧不必 Accept；
        - 命中了但从没有过时间戳（新出现/热插拔的硬件）→ ``1e9``，强制先 Accept，
          否则它会一直读着「从没采过」的值。
        """
        if not self._updated_at:
            return 1e9
        oldest: float | None = None
        now = time.perf_counter()
        try:
            hardware = list(self._computer.Hardware)
        except Exception:
            hardware = []
        for hw in hardware:
            try:
                ident = str(hw.Identifier)
                name = str(hw.Name)
                htype = str(hw.HardwareType)
            except Exception:
                continue
            if predicate(name, htype, ident):
                stamp = self._updated_at.get(ident)
                if stamp is None:
                    return 1e9
                age = now - stamp
                oldest = age if oldest is None else min(oldest, age)
            for sub in _iter_sub_hardware(hw):
                try:
                    sident = str(sub.Identifier)
                    if not predicate(str(sub.Name), str(sub.HardwareType), sident):
                        continue
                except Exception:
                    continue
                stamp = self._updated_at.get(sident)
                if stamp is None:
                    return 1e9
                age = now - stamp
                oldest = age if oldest is None else min(oldest, age)
        return 0.0 if oldest is None else oldest


    def _dump(self, hardware, depth: int) -> dict:
        """完整 dump：所有传感器字段 + 记录“骨架缓存“供快速刷新复用。"""
        sensors = []
        skeletons = []
        try:
            for sensor in hardware.Sensors:
                dumped = _dump_sensor(sensor)
                sensors.append(dumped)
                skeletons.append(_skeleton(dumped))
        except Exception:
            pass
        try:
            self._sensor_meta[str(hardware.Identifier)] = (len(sensors), skeletons)
        except Exception:
            pass

        node = {
            "name": str(hardware.Name),
            "type": str(hardware.HardwareType),
            "identifier": str(hardware.Identifier),
            "category": category_for_hardware(str(hardware.HardwareType)),
            "depth": depth,
            "sensors": sensors,
            "sub_hardware": [],
        }
        try:
            for sub in hardware.SubHardware:
                node["sub_hardware"].append(self._dump(sub, depth + 1))
        except Exception:
            pass
        return node

    def _dump_fast(self, hardware, depth: int) -> dict:
        """快速 dump：只重新读取 ``Value``，其余字段复用骨架缓存。

        为什么值这么多代码：pythonnet 每个属性访问都是一次托管调用。完整
        ``_dump`` 每个传感器要读 value/min/max/control/name/identifier/index
        七次，96 个传感器约 12ms；只读 value 约 2ms。

        安全性：
        - 缓存按「硬件 Identifier + 传感器数量 + 首尾传感器名字」校验，
          硬件树结构变了（热插拔硬盘/外接显卡、传感器重排）就退回完整 ``_dump``；
        - ``min`` / ``max`` 会被 ``Accept``（``hw.Update()``）改写，所以
          :meth:`refresh_hardware` 在 Accept 之后会作废对应硬件的骨架缓存，
          下一帧重建骨架 —— **不会把旧的 min/max 一直带下去**。
        """
        key = ""
        try:
            key = str(hardware.Identifier)
        except Exception:
            pass
        cached = self._sensor_meta.get(key)
        node = {
            "name": _safe_str(hardware, "Name"),
            "type": _safe_str(hardware, "HardwareType"),
            "identifier": key,
            "category": category_for_hardware(_safe_str(hardware, "HardwareType")),
            "depth": depth,
            "sensors": [],
            "sub_hardware": [],
        }

        sensors_ok = False
        if cached is not None:
            count, skeletons = cached
            try:
                live = list(hardware.Sensors)
            except Exception:
                live = []
            # 校验：数量 + 首尾传感器的名字。只比数量不够——传感器同数量但顺序
            # 或名字变了（换驱动模块、硬件树重排）会把 A 的值安到 B 的名字上。
            if len(live) == count and _edges_match(live, skeletons):
                sensors_ok = True
                dumped = []
                for sensor, skeleton in zip(live, skeletons):
                    try:
                        value = _number(sensor.Value)
                    except Exception:
                        sensors_ok = False
                        break
                    item = dict(skeleton)
                    item["value"] = value
                    dumped.append(item)
                if sensors_ok:
                    node["sensors"] = dumped

        if not sensors_ok:
            # 结构变化或首次：走完整路径（同时重建骨架缓存）
            full = self._dump(hardware, depth)
            if not key:
                return full
            node["sensors"] = full["sensors"]

        try:
            for sub in hardware.SubHardware:
                node["sub_hardware"].append(self._dump_fast(sub, depth + 1))
        except Exception:
            pass
        return node

    # ------------------------------------------------------------ queries

    def read_smbios(self) -> dict:
        """读取 SMBIOS 结构化静态信息（BIOS / 主板 / 整机 / CPU / 内存条 / 缓存）。

        这是 LHM 相对 WMI 的主要静态信息来源，全部走公开属性，不解析
        ``GetReport()`` 的文本。
        """
        if not self.available or self._computer is None:
            return {}
        with _LOCK:
            try:
                smbios = self._computer.SMBios
            except Exception:
                return {}
            if smbios is None:
                return {}
            return _dump_smbios(smbios)


class LhmSnapshot:
    """一次刷新的只读结果。"""

    __slots__ = ("available", "error", "is_admin", "hardware", "open_ms", "update_ms")

    def __init__(self, available, error="", is_admin=False, hardware=None,
                 open_ms=0.0, update_ms=0.0):
        self.available = available
        self.error = error
        self.is_admin = is_admin
        self.hardware = hardware or []
        self.open_ms = open_ms
        self.update_ms = update_ms

    # ---------------------------------------------------------------- 查询

    def nodes(self, category: str | None = None) -> list[dict]:
        """按类别筛选硬件节点（含子硬件）。"""
        result = []
        for node in self.hardware:
            _walk(node, category, result)
        return result

    def sensors(self, category: str, sensor_type: str | None = None) -> list[dict]:
        """取出某类别（可选某类型）的全部传感器。"""
        found = []
        for node in self.nodes(category):
            for sensor in node["sensors"]:
                if sensor_type is None or sensor["type"] == sensor_type:
                    found.append(sensor)
        return found

    def first_value(self, category: str, sensor_type: str, name: str | None = None):
        """取第一个有值的传感器数值；找不到返回 None。"""
        for sensor in self.sensors(category, sensor_type):
            if sensor["value"] is None:
                continue
            if name is None or sensor["name"] == name:
                return sensor["value"]
        return None

    def sensor_count(self) -> int:
        """传感器总数（含子硬件）"""
        return sum(len(node["sensors"]) for node in self.nodes())

    def valued_count(self) -> int:
        """有值的传感器数量"""
        return sum(
            1
            for node in self.nodes()
            for sensor in node["sensors"]
            if sensor["value"] is not None
        )

    def __repr__(self) -> str:
        if not self.available:
            return f"<LhmSnapshot unavailable: {self.error}>"
        return f"<LhmSnapshot nodes={len(self.nodes())} sensors={self.sensor_count()}>"


def _walk(node: dict, category: str | None, out: list) -> None:
    if category is None or node.get("category") == category:
        out.append(node)
    for sub in node.get("sub_hardware", ()):
        _walk(sub, category, out)


def _iter_sub_hardware(hardware):
    try:
        for sub in hardware.SubHardware:
            yield sub
    except Exception:
        return


def _safe_str(obj, attr: str) -> str:
    try:
        return str(getattr(obj, attr))
    except Exception:
        return ""


def _skeleton(dumped: dict) -> dict:
    """传感器骨架：快速刷新时只替换其中的 ``value``。

    ``min`` / ``max`` 只是「上一次完整 dump 时的快照」：它们由 ``Accept``
    改写，所以每次真 Accept 之后骨架会被作废重建（见 ``refresh_hardware``）。
    """
    return {
        "type": dumped.get("type"),
        "unit": dumped.get("unit"),
        "name": dumped.get("name"),
        "identifier": dumped.get("identifier"),
        "index": dumped.get("index"),
        "min": dumped.get("min"),
        "max": dumped.get("max"),
        "controllable": dumped.get("controllable"),
    }


def _edges_match(live, skeletons) -> bool:
    """骨架与实时传感器列表是否对得上：只比首尾两个传感器的名字。

    比数量便宜（多两次托管调用），又能在「数量没变但顺序/名字变了」时
    识别出结构变化并退回完整 dump。
    """
    if not skeletons:
        return True
    try:
        first = str(live[0].Name)
        last = str(live[-1].Name)
    except Exception:
        return False
    return first == skeletons[0].get("name") and last == skeletons[-1].get("name")


def _dump_sensor(sensor) -> dict:
    sensor_type = str(sensor.SensorType)
    try:
        controllable = sensor.Control is not None
    except Exception:
        controllable = False
    return {
        "type": sensor_type,
        "unit": default_unit(sensor_type),
        "name": str(sensor.Name),
        "identifier": str(sensor.Identifier),
        "index": int(sensor.Index),
        "value": _number(sensor.Value),
        "min": _number(sensor.Min),
        "max": _number(sensor.Max),
        "controllable": controllable,
    }


_VISITOR = None
_VISITOR_LOCK = threading.Lock()


def _get_visitor(runtime):
    """返回全局唯一的 IVisitor 实例。

    **不要每次构造都要新建一个 Visitor 类**。pythonnet 会把定义为 CLR 接口
    实现的 Python 类注册成托管类型，同名类第二次注册会抛
    ``Duplicate type name within an assembly``，导致之后所有 ``Computer``
    都构造失败——这是实测过的坑，进程内只注册一次。
    """
    global _VISITOR
    if _VISITOR is not None:
        return _VISITOR
    with _VISITOR_LOCK:
        if _VISITOR is None:
            _VISITOR = _build_visitor(runtime)
        return _VISITOR


def _build_visitor(runtime):
    """构造 IVisitor 实现：更新当前硬件及其所有子硬件。"""

    class _UpdateVisitor(runtime.IVisitor):
        __namespace__ = "HwInfoLhmVisitor"

        def VisitComputer(self, computer):
            computer.Traverse(self)

        def VisitHardware(self, hardware):
            hardware.Update()
            for sub in hardware.SubHardware:
                sub.Update()

        def VisitParameter(self, parameter):
            pass

        def VisitSensor(self, sensor):
            pass

    return _UpdateVisitor()


# ---------------------------------------------------------------- SMBIOS


def _text(value) -> str | None:
    """SMBIOS 字符串清理：去掉 NUL 填充与首尾空白。"""
    if value is None:
        return None
    text = str(value).replace("\x00", " ").strip()
    return text or None


def _props(obj) -> dict:
    """反射读取公开属性，异常属性跳过。"""
    out = {}
    if obj is None:
        return out
    try:
        properties = obj.GetType().GetProperties()
    except Exception:
        return out
    for prop in properties:
        try:
            out[prop.Name] = prop.GetValue(obj)
        except Exception:
            out[prop.Name] = None
    return out


def _dump_smbios(smbios) -> dict:
    """把 SMBios 对象转成纯 Python 结构。"""
    data = {}

    bios = _props(getattr(smbios, "Bios", None))
    if bios:
        date = bios.get("Date")
        size = bios.get("Size")
        data["bios"] = {
            "vendor": _text(bios.get("Vendor")),
            "version": _text(bios.get("Version")),
            "date": str(date)[:10] if date is not None else None,
            "size_bytes": int(size) if size is not None else None,
        }

    board = _props(getattr(smbios, "Board", None))
    if board:
        data["board"] = {
            "manufacturer": _text(board.get("ManufacturerName")),
            "product": _text(board.get("ProductName")),
            "version": _text(board.get("Version")),
            "serial": _text(board.get("SerialNumber")),
        }

    system = _props(getattr(smbios, "System", None))
    if system:
        data["system"] = {
            "manufacturer": _text(system.get("ManufacturerName")),
            "product": _text(system.get("ProductName")),
            "version": _text(system.get("Version")),
            "serial": _text(system.get("SerialNumber")),
            "family": _text(system.get("Family")),
            "wake_up": str(system.get("WakeUp")) if system.get("WakeUp") is not None else None,
        }

    enclosure = _props(getattr(smbios, "SystemEnclosure", None))
    if enclosure:
        data["enclosure"] = {
            "type": str(enclosure.get("Type")) if enclosure.get("Type") is not None else None,
            "manufacturer": _text(enclosure.get("ManufacturerName")),
            "serial": _text(enclosure.get("SerialNumber")),
            "asset_tag": _text(enclosure.get("AssetTag")),
            "sku": _text(enclosure.get("SKU")),
        }

    processors = []
    for item in getattr(smbios, "Processors", None) or ():
        props = _props(item)
        processors.append({
            "manufacturer": _text(props.get("ManufacturerName")),
            "version": _text(props.get("Version")),
            "socket": _text(props.get("SocketDesignation")),
            "core_count": props.get("CoreCount"),
            "thread_count": props.get("ThreadCount"),
            "current_speed_mhz": props.get("CurrentSpeed"),
            "max_speed_mhz": props.get("MaxSpeed"),
            "external_clock_mhz": props.get("ExternalClock"),
            "serial": _text(props.get("Serial")),
            "characteristics": str(props.get("Characteristics"))
            if props.get("Characteristics") is not None else None,
            "l1_handle": props.get("L1CacheHandle"),
            "l2_handle": props.get("L2CacheHandle"),
            "l3_handle": props.get("L3CacheHandle"),
        })
    if processors:
        data["processors"] = processors

    memory_devices = []
    for item in getattr(smbios, "MemoryDevices", None) or ():
        props = _props(item)
        memory_devices.append({
            "locator": _text(props.get("DeviceLocator")),
            "bank_locator": _text(props.get("BankLocator")),
            "manufacturer": _text(props.get("ManufacturerName")),
            "part_number": _text(props.get("PartNumber")),
            "serial": _text(props.get("SerialNumber")),
            "size_mb": props.get("Size"),
            "speed_mts": props.get("Speed"),
            "configured_speed_mts": props.get("ConfiguredSpeed"),
            "configured_voltage_mv": props.get("ConfiguredVoltage"),
            "memory_type": str(props.get("Type")) if props.get("Type") is not None else None,
        })
    if memory_devices:
        data["memory_devices"] = memory_devices

    caches = []
    for item in getattr(smbios, "ProcessorCaches", None) or ():
        props = _props(item)
        caches.append({
            "handle": props.get("Handle"),
            "designation": str(props.get("Designation"))
            if props.get("Designation") is not None else None,
            "size_kb": props.get("Size"),
            "associativity": str(props.get("Associativity"))
            if props.get("Associativity") is not None else None,
        })
    if caches:
        data["caches"] = caches

    return data
