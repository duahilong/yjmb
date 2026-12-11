"""
utils/lhm/fan_pick.py - 判断哪一路风扇是 CPU 风扇

## 为什么需要"判断"而不是"查名字"

LHM 对 SuperIO / EC 的风扇通道一律按**芯片通道编号**命名，名字里没有
"这路接的是 CPU 散热器还是机箱"的信息：

- ITE IT8613E / Nuvoton NCT6798 等台式机 SuperIO → ``Fan #1`` … ``Fan #N``
- 笔记本 EC → 常见 ``Fan #1``，个别固件给 ``CPU Fan``
- 少数板子干脆只有裸名 ``Fan``

而"主板型号 → 哪一路是 CPU"的对照表无法穷举（几百个型号 × 各版 BIOS），
写死就一定会有漏判，判错比不判更糟（把机箱风扇标成 CPU 风扇）。

## 判据（从强到弱）

1. **配置覆盖**：``config.yaml`` 里 ``fan_mapping``（主板型号 + 风扇名）命中即采纳；
2. **只有一路在转**：机箱风扇没接 / 只在 CPU 位置接了风扇时唯一可能；
3. **转速波动差异**：CPU 风扇随 CPU 温度调速，机箱风扇转速基本恒定。
   实测本机（i3-10100 + B460，8 线程满载 25 秒）：

   | 通道 | 均值 | 标准差 | 变异系数 |
   |---|---|---|---|
   | ``Fan #2``（CPU 散热器） | 1267 RPM | 16.7 | **0.0132** |
   | ``Fan #3``（机箱） | 1180 RPM | 2.1 | 0.0018 |

   分差 7 倍，判据有效；**分差不够大时宁可不下结论**（返回 ``none``），
   界面上就不把风扇写进 CPU 卡片，避免说谎。

## 性能约束（重要）

全部计算都基于**已经刷新好的快照字典**，不碰 LHM：

- 不新增 ``Accept``（一次 60~90ms，是刷新成本的全部来源）；
- 不新增硬件组（``motherboard`` 组实时采样里本来就开着）；
- 不读驱动、不做 IO：一次 ``observe()`` + ``decide()`` 是微秒级的纯 Python
  字典遍历 + 小数运算（实测见 ``tools/bench_fan_pick.py``）。

因此接在 1Hz 采样线程上不会影响启动速度与界面流畅度。
"""
from __future__ import annotations

from collections import deque

# 判定置信度
CONFIDENCE_PROFILE = "profile"      # 配置覆盖命中
CONFIDENCE_NAME = "name"            # 固件自己把这一路叫「CPU Fan」
CONFIDENCE_ONLY_ONE = "only_one"    # 只有一路风扇在转
CONFIDENCE_VARIANCE = "variance"    # 波动差异显著
CONFIDENCE_NONE = "none"            # 无法判断

FAN_TYPE = "Fan"
CONTROL_TYPE = "Control"

#: 历史窗口（采样点数）。1Hz 采样下约 30 秒，够覆盖一次 CPU 负载起伏
DEFAULT_WINDOW = 30
#: 至少要有这么多个采样点才敢比较波动
MIN_SAMPLES = 5
#: 变异系数（stdev / mean）的最小绝对值门槛：低于它视为"转速没变化"
MIN_CV = 0.004
#: 冠军的变异系数至少要是第二名的这么多倍，否则算"分不开"
MIN_RATIO = 1.6


def _number(value) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def fans_from_snapshot(snapshot) -> list[dict]:
    """主板组里的全部风扇通道：``[{"name","rpm","control","node","key"}]``。

    ``Control``（PWM 百分比）与 ``Fan`` 同名配对——LHM 对同一路输出两个传感器，
    名字完全一致，所以直接用名字做 key 就能配上，不需要额外 IO。

    ``key`` 是历史序列的键：同一块板上通道名唯一时就是名字本身；多块 SuperIO
    出现同名通道（如两块芯片都有 ``Fan #1``）时加上节点名，避免两路转速串进
    同一条历史、互相污染波动判定。
    """
    if snapshot is None or not getattr(snapshot, "available", False):
        return []

    fans: list[dict] = []
    for node in snapshot.nodes("motherboard"):
        controls: dict[str, float | None] = {}
        readings: list[tuple[str, float | None]] = []
        for sensor in node.get("sensors") or ():
            kind = sensor.get("type")
            name = (sensor.get("name") or "").strip()
            if not name:
                continue
            if kind == CONTROL_TYPE:
                controls.setdefault(name, _number(sensor.get("value")))
            elif kind == FAN_TYPE:
                readings.append((name, _number(sensor.get("value"))))
        node_name = (node.get("name") or "").strip()
        for name, rpm in readings:
            fans.append({
                "name": name,
                "rpm": rpm,
                "control": controls.get(name),
                "node": node_name,
                "key": name,
            })

    duplicated = {fan["name"] for fan in fans if sum(1 for other in fans if other["name"] == fan["name"]) > 1}
    for fan in fans:
        if fan["name"] in duplicated and fan["node"]:
            fan["key"] = f"{fan['node']}|{fan['name']}"
    return fans


def _coefficient_of_variation(values: list[float]) -> float:
    """变异系数：标准差 / 均值。均值太小（风扇几乎停转）时按 0 处理。

    手算而不调 ``statistics.pstdev``：后者走精确的有理数运算，
    30 个点的窗口实测 28µs，而这里每帧、每路风扇都要算一次。
    自己算只需 1.5µs（快 18 倍），精度差异对 0.004 这种阈值毫无影响。
    """
    count = len(values)
    if count < 2:
        return 0.0
    total = 0.0
    for value in values:
        total += value
    mean = total / count
    if mean <= 0.0:
        return 0.0
    squared = 0.0
    for value in values:
        delta = value - mean
        squared += delta * delta
    return (squared / count) ** 0.5 / mean


class FanPicker:
    """累积风扇转速历史，判定 CPU 风扇。线程内单实例使用即可。"""

    def __init__(self, mapping: dict | None = None, window: int = DEFAULT_WINDOW,
                 min_samples: int = MIN_SAMPLES, min_cv: float = MIN_CV,
                 min_ratio: float = MIN_RATIO):
        self._mapping = dict(mapping) if isinstance(mapping, dict) else {}
        self._window = max(3, int(window))
        self._min_samples = max(2, int(min_samples))
        self._min_cv = float(min_cv)
        self._min_ratio = float(min_ratio)
        self._history: dict[str, deque] = {}
        self._last: list[dict] = []

    # ------------------------------------------------------------ 采样

    def observe(self, snapshot) -> list[dict]:
        """记录一帧风扇转速并返回这一帧的风扇列表。"""
        fans = fans_from_snapshot(snapshot)
        for fan in fans:
            rpm = fan["rpm"]
            if rpm is None:
                continue
            key = fan.get("key") or fan["name"]
            series = self._history.get(key)
            if series is None:
                series = deque(maxlen=self._window)
                self._history[key] = series
            series.append(rpm)
        self._last = fans
        return fans

    def reset(self) -> None:
        self._history.clear()
        self._last = []

    # ------------------------------------------------------------ 判定

    def decide(self) -> dict:
        """返回 ``{"name","rpm","control","confidence","fans"}``。

        ``confidence == "none"`` 时 ``name`` / ``rpm`` 均为 ``None``，
        调用方**不要**把风扇值写进 CPU 卡片。
        """
        fans = list(self._last)
        result = {
            "name": None, "rpm": None, "control": None,
            "confidence": CONFIDENCE_NONE, "fans": fans,
        }
        spinning = [fan for fan in fans if (fan.get("rpm") or 0.0) > 0.0]
        if not spinning:
            return result

        by_profile = self._from_profile(spinning)
        if by_profile is not None:
            return _decided(result, by_profile, CONFIDENCE_PROFILE)

        by_name = self._from_name(spinning)
        if by_name is not None:
            return _decided(result, by_name, CONFIDENCE_NAME)

        if len(spinning) == 1:
            return _decided(result, spinning[0], CONFIDENCE_ONLY_ONE)

        by_variance = self._from_variance(spinning)
        if by_variance is not None:
            return _decided(result, by_variance, CONFIDENCE_VARIANCE)
        return result

    # ------------------------------------------------------------ 内部判据

    def _from_profile(self, spinning: list[dict]) -> dict | None:
        board = str(self._mapping.get("board") or "").strip().lower()
        wanted = str(self._mapping.get("cpu") or "").strip().lower()
        if not wanted:
            return None
        for fan in spinning:
            if fan["name"].strip().lower() != wanted:
                continue
            if board and board not in (fan.get("node") or "").lower():
                # 配置是给另一块主板写的，忽略
                continue
            return fan
        return None

    def _from_name(self, spinning: list[dict]) -> dict | None:
        """固件自己把这一路叫「CPU Fan」/「CPU 风扇」时直接采纳。

        不少主板（尤其笔记本 EC 与部分台机 BIOS）会给 CPU 散热器那一路起
        带 ``CPU`` 的名字，这是**最可靠**的信号，比转速波动更硬。
        只有一路命中才采纳，避免 ``CPU Fan`` / ``CPU Fan 2`` 这种歧义。
        """
        hits = [fan for fan in spinning if "cpu" in str(fan.get("name") or "").lower()]
        return hits[0] if len(hits) == 1 else None

    def _from_variance(self, spinning: list[dict]) -> dict | None:
        """找转速变异系数明显最大的那一路。

        两趟循环而不是 ``sorted()``：风扇只有 2~6 路，但这里每秒都会跑，
        没必要为几个元素付一次排序/切片的内存分配（实测省 ~60%）。
        """
        top_cv = -1.0
        second_cv = -1.0
        top_fan = None
        for fan in spinning:
            series = self._history.get(fan.get("key") or fan["name"])
            if series is None or len(series) < self._min_samples:
                return None  # 样本还不够，先不判
            cv = _coefficient_of_variation(series)
            if cv > top_cv:
                second_cv = top_cv
                top_cv = cv
                top_fan = fan
            elif cv > second_cv:
                second_cv = cv
        if top_fan is None or top_cv < self._min_cv:
            return None
        if second_cv > 0.0 and top_cv < self._min_ratio * second_cv:
            return None
        return top_fan

    def history(self, name: str) -> list[float]:
        """某一路的历史转速（调试 / 测试用）。

        传通道名即可（``"Fan #2"``）；多节点同名时也可以传完整 key
        （``"ITE IT8613E|Fan #2"``）。
        """
        series = self._history.get(name)
        if series is not None:
            return list(series)
        for key, values in self._history.items():
            if key.endswith(f"|{name}"):
                return list(values)
        return []


def _decided(base: dict, fan: dict, confidence: str) -> dict:
    decided = dict(base)
    decided["name"] = fan["name"]
    decided["rpm"] = fan["rpm"]
    decided["control"] = fan.get("control")
    decided["confidence"] = confidence
    return decided


# ---------------------------------------------------------------- 展示


def fan_rows(fans: list[dict]) -> list[tuple[str, str]]:
    """把风扇列表转成属性行：``("风扇 #2", "1267 RPM · PWM 60%")``。

    未接的风扇位（转速 0 且无 PWM）不展示，避免主板页面全是 0 RPM 噪音。

    标签规则：只有**以 ``Fan`` 开头**的裸通道名才补成「风扇 #N」；
    ``CPU Fan`` / ``GPU Fan`` 这类固件已经给了语义的名字原样保留
    （旧实现会把它们显示成别扭的「风扇 CPU」）。
    """
    rows: list[tuple[str, str]] = []
    for fan in fans or []:
        rpm = fan.get("rpm")
        control = fan.get("control")
        if not rpm and control is None:
            continue
        parts = []
        if rpm is not None:
            parts.append(f"{rpm:.0f} RPM")
        if control is not None:
            parts.append(f"PWM {control:.0f}%")
        name = str(fan.get("name") or "").strip()
        if name.lower().startswith("fan"):
            label = f"风扇 {name[3:].strip()}".rstrip()
        else:
            label = name
        rows.append((label, " · ".join(parts)))
    return rows


def temperature_rows(snapshot) -> list[tuple[str, str]]:
    """主板组的温度读数（SuperIO 上通常有 3~4 路，其中一路是 CPU 附近）。"""
    if snapshot is None or not getattr(snapshot, "available", False):
        return []
    rows: list[tuple[str, str]] = []
    for sensor in snapshot.sensors("motherboard", "Temperature"):
        value = _number(sensor.get("value"))
        if value is None:
            continue
        name = (sensor.get("name") or "").replace("Temperature", "温度").strip()
        rows.append((name, f"{value:.0f} °C"))
    return rows
