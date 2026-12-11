# LibreHardwareMonitorLib 接入层

本文记录 `utils/lhm/` 的设计、踩过的坑与后续接入步骤。规划背景见
[librehardwaremonitorlib_guide.md](librehardwaremonitorlib_guide.md)。

## 当前状态（2026-12-10，v0.4.0）

**已完成：基础层 + CPU/GPU 字段接入 + 总览实时监控卡（处理器 / 内存）+ 黑框与提权。**
八类采集的字段结构没有变化；CPU 的 4 个静态字段改由 LHM 提供，其余仍走 WMI。
温度/风扇/功耗/DIMM 温度**不进入采集字典**，只在总览实时卡片展示。

- `utils/lhm/loader.py` — 托管 DLL 发现与加载，失败不抛异常；含 clr_loader 黑框补丁
- `utils/lhm/session.py` — `LhmSession`（Computer 生命周期）与 `LhmSnapshot`（归一化快照）
- `utils/lhm/provider.py` — 一次采集批次内共享的会话（Open 昂贵，不能大家各开一个）
- `utils/lhm/units.py` — 单位换算（下面单独说明）
- `utils/lhm/sensor_types.py` — SensorType / HardwareType 到项目类别的映射
- `utils/lhm/gpu_info.py` — 显卡名称归一化与 VEN/DEV 匹配（LHM ↔ WMI ↔ NVML）
- `utils/lhm/memory_info.py` — DIMM 温度提取（过滤 SPD 阈值/分辨率）与内存占用
- `gui/live_cpu.py` — 后台实时采样线程（psutil 每秒 + LHM 每 3 秒）
- `utils/lhm/runtimes/` — 9 个托管 DLL（含来源与更新方法说明）
- `utils/subprocess_safe.py` — 子进程统一入口，禁止弹控制台窗口
- `utils/startup_trace.py` — 启动诊断（默认关闭）
- `utils/verify_lhm.py` — 打包后 LHM 自检入口

## 判断某个字段该不该走 LHM

按顺序过四条，前一条能否决后一条：

1. **LHM 有没有对应字段**——没有就继续用 WMI，不为迁而迁。
2. **语义是否等价**——同名不同义不算。`MaxClockSpeed`（标称）
   ≠ SMBIOS `MaxSpeed` ≠ 实时 `Clock`。
3. **是否需要提权 / 是否昂贵**——只是省事但拖慢采集的，不值得。
4. **是否做过对照验证**——只在本机比过一次的，标为实验性，不做默认来源。

配套一条硬规则：**合并后的字段语义必须一致**，不能「有权限时给 A 含义、
没权限时给 B 含义」。

## CPU 字段判定结果（2026-12-10 实测）

| 字段 | 来源 | 判定 |
|---|---|---|
| 名称 | LHM SMBIOS `Processors[0].Version` | ✅ 已切 |
| 插槽 | LHM `SocketDesignation` | ✅ 已切 |
| 核心数 | LHM `CoreCount` | ✅ 已切 |
| 线程数 | LHM `ThreadCount` | ✅ 已切 |
| 厂商 | WMI `Manufacturer` | ⏸ 待定：`GenuineIntel` vs `Intel(R) Corporation` |
| 架构 | WMI `Architecture` | ❌ LHM 无等价字段 |
| 基础频率 | WMI `MaxClockSpeed` | ❌ LHM 三个数含义都不同 |
| L2/L3 缓存 | WMI `L2CacheSize/L3CacheSize` | ⏸ 待查：SMBIOS 缓存条目的单位与拓扑未定 |
| 指令集 | 项目 CPUID 逻辑 | ❌ LHM 只给原始 CpuId 数据 |
| 虚拟化 | WMI/系统状态 | ❌ 硬件支持 ≠ 系统已启用 |
| 当前负载 | psutil | ⏸ 与温度一起延后到传感器阶段 |

切换后 `python main.py --json` 输出与 WMI 版逐字段一致；全量采集耗时
1.19~1.20s（改动前 1.1~1.2s），顺序采集 2.08s，错误 0。

## GPU 字段判定结果（2026-12-10 实测）

LHM 的 GPU 节点与 WMI `Win32_VideoController` 是两套独立枚举，只能靠名称/PCI 配对
（按列表下标必串号，多卡机器上尤其危险）。配对逻辑在
[utils/lhm/gpu_info.py](<D:/Code-Project/jkmb/utils/lhm/gpu_info.py>)：

1. 归一化名称完全相同（`NVIDIA GeForce RTX 2080 Ti` → `nvidiageforcertx2080ti`）
2. LHM 标识里的 `VEN_xxxx&DEV_xxxx` 与 WMI `PNPDeviceID` 相同
3. 同厂商类别下只有唯一候选 —— 多个候选一律放弃，宁缺勿错

| 字段 | 来源 | 说明 |
|---|---|---|
| 负载_百分比 | LHM `Load` / `GPU Core` | 已切。NVIDIA 实测与 pynvml 数值一致（17.0%） |
| 显存使用_MB | LHM `SmallData` / `GPU Memory Used` | 已切。LHM 给 MB 数值 |
| 显存_MB | LHM `SmallData` / `GPU Memory Total` | 仅在原值为空或非正时补齐 |
| 名称/厂商/驱动/分辨率/刷新率/状态 | WMI | 保持原实现，LHM 无等价字段 |

**Intel 核显的已知限制**：LHM 的 `GpuIntel` 节点**没有** `GPU Core` 负载传感器，
只有 `D3D 3D` 等引擎计数器。`D3D 3D` 是单个引擎的占用，与 NVIDIA 的
`GPU Core`（整体利用率）语义不同，**因此不做冒充**，核显的负载/显存使用保持 `null`。
核显的 `D3D Shared Memory` 是共享内存，也不是独立显存。

> 上一轮我判断"LHM 能补上核显数据"，这条实测后被推翻：**核显拿不到负载与独立显存**。

### pynvml 仍保留

LHM 已经能独立提供 NVIDIA 的负载与显存，但 pynvml 暂不删除，作为兜底：
只有在 LHM 未启用、不可用或某项传感器缺失时才去填 `None` 字段，不覆盖
LHM 的值。等 LHM 在多台机器上稳定后再考虑移除。

### 传感器模式的开销

GPU 指标需要 LHM 传感器，因此 `core/manager.py` 在采集类别包含 `gpu`（或
`sensors`，或全量采集）时以 `enable_sensors=True` 打开会话：

| 模式 | open | refresh |
|---|---|---|
| 只读 SMBIOS | 209 ms | 0 |
| 全部组 + 传感器 | 254 ms | 83 ms |

本机全量采集 A/B（LHM 开 vs 关）：1.57s vs 1.58s，**无可测差异**——CLI 并行采集
中这段开销被 WMI 采集掩盖。

## 总览 CPU 卡片的实时采样（0.2.8 起）

总览左上角「处理器」卡片已完全改为实时监控：**占用百分比 + 温度/风扇/功耗 + 60 点占用曲线**。
布局上温度/风扇/功耗收在卡片右上角（与标题同排），纵向空间全部给曲线。

指标卡与左右面板由 `ResponsiveGrid` 按可用宽度自动换行（指标卡 4↔2 列，
面板 2→1 列），避免窄窗口把卡片挤塌导致文字折行与裁切。

### 三个布局坑（都是实测踩出来的）

**1. 长文案会撑宽卡片。** 右上角那串「温度 · 风扇 · 功耗」若用普通 `QLabel`，
它的 `minimumSizeHint` 等于整段文字宽度；栅格必须容纳这张卡的最小宽度，
于是处理器卡比其它三张宽，且窗口变窄也压不下去。现在四张卡统一
`setMinimumWidth`，按 stretch 均分（实测宽度差 ≤1px）。

**2. 空间不够要折行，不要省略号。** 一度用自绘省略的 `ElidedLabel`，但那是在
有空间的情况下丢信息——实测卡片 182px 高 = 边距 20 + 间距 10 + 标题 24 +
数值 46 + 曲线 80，而曲线最小只需 46px，标题行撑到 2 行后曲线仍有 52px。
现在改为标题行内 `wordWrap` 折行，文字完整保留。

**3. 折行要防"越缩越小"。** 若在 `setText()` 里写入省略后的文本，`sizeHint`
会跟着变小，布局只给几个像素，最后只剩「…」。正确做法是只存原文、绘制时再处理。

**两个数据源必须分开**（依据 `tools/bench_live_refresh.py` 实测，管理员模式）：

| 指标 | 来源 | 单次成本 | 采样节奏 |
|---|---|---|---|
| CPU 占用 | `psutil.cpu_percent` | 1~5 ms | 每 1 秒 |
| 温度 / 风扇 / 功耗 | LHM `cpu` + `motherboard` 组 | **refresh 稳定 375 ms** | 每 3 次采样（约 3 秒）|

按 1Hz 连续调用 LHM 会占掉近 40% 单核，所以温度/风扇走低频刷新，
曲线则靠 psutil 保持每秒一个点。实测 9 秒拿到 7 个采样点（LHM 刷新那一次
会把周期拉长到约 1.3 秒），温度 46~47 °C、风扇 1363~1400 RPM 全部有值。

### 线程与资源约束

- 采样在 `gui/live_cpu.py` 的 `LiveCpuWorker`（QThread）里，LHM `Computer`
  的整个生命周期都在该线程内——它不能跨线程使用。
- **只在总览页运行**：`MainWindow.navigate` 切换页面时起停，离开就停，
  不让它后台白烧 375ms/次。
- **采集前必须停掉**：采集批次（`core._lhm_batch`）会另开一个 Computer，
  两个同时持有 PawnIO 驱动句柄有风险。`start_collect()` 先 stop，
  采集结束再 start。
- 关窗时 `closeEvent` 会 stop，释放会话。

### 读不到时的表现

非管理员或传感器不可用时，卡片不会显示 0 或假数据：

- 只有占用可用 → 副标题显示「温度/风扇需管理员权限」
- LHM 打开失败 → 显示具体 `session.error`
- 完全没有采样 → 显示「正在等待采样」




## 使用方式

```python
# 采集层：整批共用一个会话（manager 已自动处理）
from core.manager import _lhm_batch

with _lhm_batch(["cpu"]):
    ...

# collector 内：只读本批次缓存的 SMBIOS
from utils.lhm import provider
processor = provider.first_processor()
snapshot = provider.snapshot()          # 同批次只真正刷新一次
```

## 内存卡片的实时监控（0.4.0）

「内存」卡片与 CPU 卡片样式一致：占用百分比 + 右上角 DIMM 温度 + 占用曲线。
**显示规则：有几根内存条报温度就显示几个**——两根显示 `30.5 °C · 29.2 °C`，
一根只显示一个，一根都没有时显示「内存温度需管理员权限」。

| 指标 | 来源 | 成本 |
|---|---|---|
| 内存占用 | `psutil.virtual_memory().percent` | 可忽略 |
| DIMM 温度 | LHM `memory` 组（SPD 走 SMBus） | **打开约 2.3 秒（一次性）**，之后每次 refresh 约 +30ms |

实测（管理员，本机双条 Golden Empire DDR5）：

```
DIMM #0 = 30.5 °C    DIMM #2 = 29.25 °C
open=3148ms  refresh=425ms（cpu 375 + memory 约 33 + 其他）
```

### 必须过滤"假温度"

`memory` 节点下的 `Temperature` 传感器有一堆不是读数的：

| 传感器名 | 是什么 | 是否显示 |
|---|---|---|
| `DIMM #0` / `DIMM #2` | 内存条温度 | ✅ |
| `Thermal Sensor High Limit` (55) | SPD 里写的告警阈值 | ❌ |
| `Thermal Sensor Critical High Limit` (85) | 上限阈值 | ❌ |
| `Temperature Sensor Resolution` (0.25) | 分辨率 | ❌ |

`utils/lhm/memory_info.py` 用正则 `^DIMM #?N$` 判定，并排除含
`limit` / `resolution` / `threshold` 的名字。不做这层过滤，卡片上会冒出
55 °C、85 °C、0.25 °C 三个"温度"。

### 打开期间的空白

SPD 打开要 2–3 秒。采样线程在这之前**先发一帧只有 psutil 的采样**
（`sensors_ready: false`），曲线立刻开始动，温度等就绪后再补上。

## 必须遵守的约束

1. **运行时：默认 netfx（.NET Framework 4.x）**。`loader._configure_runtime()`
   在导入 `clr` 前设 `PYTHONNET_RUNTIME=netfx`，配合 `runtimes/` 里的 **net472**
   资产——.NET Framework 4.8 是 Windows 自带组件，用户机器不用装任何东西。
   手动在别处 `import clr` 会绕过这一步（pythonnet 默认会拿 netfx，但版本
   探测与错误提示就不是我们这套了）。
   coreclr 仍是**可选回退**（`HWINFO_DOTNET_RUNTIME=coreclr`），那时才需要
   .NET 10 或 `HWINFO_BUNDLE_DOTNET=1` 内嵌运行时。
2. **DLL 平铺**：`runtimes/` 下不能按 TFM 分子目录；也不能混用 net10.0 资产
   （netfx 下会报 `TypeLoadException`，见 `runtimes/README.md`）。
3. **进程内单实例**：LHM 内部非线程安全，`session.py` 用模块级锁串行化所有访问。
4. **Visitor 只注册一次**：pythonnet 会把实现 CLR 接口的 Python 类注册成托管类型，
   每次新建同类会抛 `Duplicate type name within an assembly`，随后**所有**
   `Computer` 构造都失败。`_get_visitor()` 已做全局缓存。
5. **null 与 NaN 都表示读不到**：`_number()` 统一转成 `None`。
6. **批次必须成对**：`open_batch()` / `close_batch()` 用嵌套计数，
   未真正开启的句柄退出时不得减深度。


## 单位换算（踩坑记录）

LHM 的 `SensorType` 只表示语义大类，**不保证数值尺度**。本机实测：

| 现象 | 例子 | 处理 |
|---|---|---|
| 功率混在 `Load` 里 | NVIDIA `GPU Power` = 26.9（Load/%）| `units` 改判为 W |
| `Data` 尺度不一 | 内存 `Memory Used` = 17.7（GB 数值）<br>显存 `GPU Memory Total` = 11264（MB 数值）| 分别按 GB / MB 换算成字节 |
| 存储容量是 GB 数值 | `Total Space` = 1000.205 | 按 GB 换算 |

规则按 `(类别, 类型, 传感器名)` 精确匹配，**匹配不到就原样返回**，绝不猜测。
新增硬件时若发现数值明显不对，先来 `units.py` 加规则，不要在展示层做粗略除法。

## 实测数据（不入库）

LHM 的完整体检结果（463→610 个传感器、每项读数与单位）体积约 850 KB 且含本机
硬件信息，**未纳入版本库**（`.gitignore` 已忽略 `docs/lhm-sensors/`）。

需要复现时用 `tools/` 下的脚本 + 示例代码重新采集即可，采集入口见
[utils/lhm/session.py](<D:/Code-Project/jkmb/utils/lhm/session.py>) 的
`LhmSession.read_smbios()` 与 `refresh()`。

## 权限与降级

本机实测（LHM 0.9.6）：

| | 非管理员 | 管理员 |
|---|---|---|
| 传感器实例 | 463 | 610 |
| 有值 | 384 | 606 |
| 存储节点 | 0 | 2 块 NVMe |
| CPU 温度 / 主板 SuperIO | 无 / 无 | 51 个 / 7 温度 + 8 风扇 |

### 自动提权（0.2.7 起）

GUI 版 EXE 的 manifest 声明了 `requireAdministrator`（`build/hwinfo.spec` 的
`uac_admin=True`），**双击即请求管理员权限，Python 侧不需要任何额外代码**。

是否弹 UAC 完全由系统策略决定，程序无法绕过：

| 系统设置 | 双击后的表现 |
|---|---|
| `ConsentPromptBehaviorAdmin = 0`（组策略「不提示直接提升」）| **静默提权，无任何弹窗**（Coke 本机即此设置） |
| Windows 默认（`= 5`，提示同意） | 出现一次 UAC 确认框，点「是」后启动 |
| 标准用户账户 | 需要输入管理员用户名与密码 |

**实测（本机，静默提权）**：启动轨迹记录 `admin=True`，主窗口显示耗时
**735ms**，与提权前的 726ms 基本一致，即提权本身没有可感知的启动开销。

**控制台版 `HWInfoCLI.exe` 保持 `asInvoker`**：脚本调用不应每次都弹 UAC。
因此 CLI 在非管理员下读不到 CPU 温度/主板传感器，需要时自行以管理员运行。

### 传感器组的代价（决定什么时候开什么组）

管理员模式下逐组实测（`tools/bench_admin_lhm.py`）：

| 组 | open | refresh | 内容 |
|---|---|---|---|
| cpu | 458 ms | 406 ms | 51 个 CPU 温度/功耗/频率 |
| motherboard | 147 ms | 8 ms | 7 温度 + 8 风扇 + 14 电压 |
| **memory（DIMM SPD）** | **2332 ms** | 33 ms | 内存时序与温度 |
| gpu | 171 ms | 78 ms | 38 个传感器 |
| storage | 133 ms | 33 ms | 2 块盘 SMART |

**`memory` 组是唯一的大头（2.3 秒）**，不是 storage。因此：

- `lhm.sensor_groups` 默认只有 `["gpu"]` —— 满足 GPU 负载显存，成本最低
- `lhm.memory_spd: false` —— DIMM SPD 默认不读，需要时打开
- 传感器页将来按需追加 `cpu` / `motherboard` / `storage`

另注：LHM 的 **Intel 核显节点需要同时开启 `cpu` 组才会被枚举**，只开 `gpu`
组只能看到独显。核显目前没有负载传感器，暂时不影响。


## 子进程不得弹控制台窗口

GUI 版 EXE 是 `WINDOWS_GUI` 子系统、没有自己的控制台。任何子进程如果不显式
禁止，Windows 会为它分配新控制台窗口，用户看到的就是「黑框一闪」。

实测（`pythonw.exe` 模拟无控制台父进程，调用 `netsh wlan show interfaces`）：

| 方式 | 观察到可见控制台窗口 |
|---|---|
| 直接 `subprocess.run`（默认） | **5~6 次** `PseudoConsoleWindow` |
| 经 `utils.subprocess_safe.run` | **0 次** |

所以**所有**子进程统一走 [utils/subprocess_safe.py](<D:/Code-Project/jkmb/utils/subprocess_safe.py>)：

```python
from utils.subprocess_safe import run, run_text

out = run_text(["netsh", "wlan", "show", "interfaces"], timeout=5, encoding="mbcs")
```

封装做的事：
- `creationflags = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP`
- `startupinfo` 强制 `SW_HIDE`（兜底：极少数程序无视标志位自己开窗）
- 强制 `capture_output=True`，子进程不能直接写 GUI 的 stdout
- `check=False`，返回码交给调用方，避免异常吞掉诊断信息

`utils/powershell.py` 已改为复用该封装，不再自己拼 `creationflags`。
`tests/test_subprocess_safe.py` 里有一条**回归守卫**：扫描全项目，发现
`subprocess.run/Popen/call/check_output` 的直接调用就失败（白名单只有封装本体）。

## 黑框根因：clr_loader 探测 .NET 运行时（已修复）

**现象**：双击 `HWInfo.exe`（asInvoker，非管理员）启动时黑框一闪；右键「以管理员
身份运行」则不出现。

**根因**：`clr_loader/util/find.py:70`

```python
out = check_output([str(dotnet_cli), "--list-runtimes"], encoding="UTF8")
```

pythonnet 初始化 coreclr 时用它探测已安装的 .NET 运行时。该调用
**既没有 `CREATE_NO_WINDOW`，也没有隐藏 `startupinfo`**，在无控制台的 GUI 进程里
就会分配真正的控制台窗口。

**实测证据**：

| 场景 | 结果 |
|---|---|
| `pythonw` 下直接执行 `dotnet --list-runtimes` | **2 个**可见控制台窗口（`CASCADIA_HOSTING_WINDOW_CLASS` + `PseudoConsoleWindow`） |
| 启动轨迹（修复前） | `SUBPROCESS_WARNING` 1 次，`CONSOLE_WINDOW_DETECTED` 1~2 次 |
| 启动轨迹（修复后） | `SUBPROCESS_WARNING` **0** 次，`CONSOLE_WINDOW_DETECTED` **0** 次 |

**修复**：`utils/lhm/loader.py` 的 `_patch_clr_loader_dotnet_probe()` 在
`import clr` **之前**把 `clr_loader.util.find.find_runtimes_using_cli` 替换成走
`utils/subprocess_safe` 的版本，输出解析逻辑与原实现一致。上游结构变化时静默
放弃，不影响 LHM 可用性。

注意：探测本身仍然发生（日志里能看到 `dotnet.EXE --list-runtimes`），只是现在
带 `CREATE_NO_WINDOW=True startupinfo_hidden=True`，不再产生可见窗口。

## 启动诊断（排障工具）

`utils/startup_trace.py`，默认关闭，启用方式：

- 环境变量 `HWINFO_STARTUP_TRACE=1`
- EXE 同目录 / 项目根目录放 `debug.cfg`，内容 `startup_trace=1`
- 日志路径：`%TEMP%\hwinfo_startup_<时间戳>.log`

记录内容：

- 各阶段时间戳（导入、依赖预热、QApplication、主窗口、采集开始/结束、各 collector 耗时）
- **每一个子进程**（命令行 + `creationflags` + 是否带 `CREATE_NO_WINDOW`），未带则打 `SUBPROCESS_WARNING`
- **控制台窗口监控**：25ms 采样 `ConsoleWindowClass` / `PseudoConsoleWindow` /
  `CASCADIA_HOSTING_WINDOW_CLASS`，出现即记录 hwnd、owner pid、采样期间的新进程
- 未捕获异常也写进同一份日志

## 打包

`build/hwinfo.spec` 已加入 `utils/lhm/runtimes` 与 `clr` 隐式导入。

### 打包验证结果（2026-12-10，已通过）

单文件 GUI EXE（`console=False`）没有 stderr，为此内置了自检入口：

```powershell
$env:HWINFO_VERIFY_LHM = "1"
$env:HWINFO_VERIFY_OUT = "$env:TEMP\hwverify.json"
.\dist\HWInfo.exe            # 自检后直接退出，不启动 GUI
Get-Content $env:TEMP\hwverify.json
```

实测输出（`frozen: true` 即打包环境）：

```
load_runtime  : available=True, dll_dir=...\_MEI*\utils\lhm\runtimes, missing_optional=[]
open_session  : available=True, open_ms=10.0, is_admin=False
read_smbios   : BIOS P.60 / 主板 Z790MPOWER / CPU 24 核 24 线程 / 2 条 24GB DDR5
sensors_session: nodes=3, sensors=162, valued=86
```

即 **pythonnet + coreclr + LHM 托管 DLL 在打包后的单文件 EXE 里可正常工作**，
静态 SMBIOS 与传感器遍历都可用。

另有一个控制台变体 `build/hwinfo-cli.spec`（`dist/HWInfoCLI.exe`），
用于在终端直接跑 `--debug` 和 `--json`，排查现场问题更方便。

注意事项：
- EXE 体积 52.4 MB（改动前 48.2 MB），主要是 LHM 托管 DLL 与 pythonnet。

## 惰性刷新（性能约束）
`LhmSession(enable_sensors=False)` 是**默认**，此时：

- 不开启任何硬件组（`IsCpuEnabled` 等全为 False）
- 不注册 Visitor、不调用 `Accept`
- 只读 `Open()` 阶段就已填充的 SMBIOS

本机实测：开启 5 个硬件组 + 遍历一次硬件树，`Open()` 需 **391~592ms**；
全部关闭后只需 **10~11ms**，快约 40 倍。当前采集流程没有任何传感器消费方，
因此默认走惰性路径；做传感器展示时再传 `enable_sensors=True`。


## 下一步（按顺序）

1. ~~采集层共享会话~~ ✅ 已完成（`utils/lhm/provider.py` + manager 批次包装）
2. ~~打包验证~~ ✅ 已完成（`HWINFO_VERIFY_LHM=1` 自检入口，见「打包」节）
3. ~~GPU 负载/显存改用 LHM~~ ✅ 已完成（`utils/lhm/gpu_info.py` + 配对逻辑）
4. ~~管理员模式验证~~ ✅ 已完成（GUI manifest `requireAdministrator`，提权后 CPU 温度
   51 个、主板风扇 8 个、NVMe 2 块全部可读，见「权限与降级」节）
5. ~~总览处理器卡实时监控~~ ✅ 已完成（0.2.8，`gui/live_cpu.py`）
6. ~~总览内存卡实时监控（DIMM 温度）~~ ✅ 已完成（0.4.0，`utils/lhm/memory_info.py`）
7. **下一步**：显卡卡也做实时（占用/温度/显存曲线）——需先确认 LHM 的
   GPU 温度/占用与 NVML 的口径差异
8. 传感器类别：新增 `sensors` 类别（CPU 温度功耗、主板温度风扇电压、SSD SMART），
   需要同步 `core/constants.py`、`gui/values.py`、`gui/pages/detail.py`。
9. 静态规格迁移：按字段逐个从 WMI 切到 `read_smbios()`，每迁一个字段补一个对照测试。
10. 观察若干版本后再考虑移除 pynvml。

## 待解决的已知问题

- CPU 厂商字符串：WMI `GenuineIntel` vs SMBIOS `Intel(R) Corporation`，
  切换会改变页面显示与搜索命中，需先定展示规范。
- CPU 缓存：SMBIOS 每条缓存 `Size`（如 L3=33344）与项目现有 `L3缓存_MB=36`
  口径不同，迁移前必须先确认单位与拓扑。
- 存储设备与 Windows 磁盘的对应关系（`/nvme/0` → `Win32_DiskDrive`）未建立，
  不能按枚举顺序配对。
- 网络节点含大量 Npcap/WFP 虚拟项（本机 59 个），接入前需过滤。
- ~~`Open()` 在管理员模式下很慢，需要评估是否只在需要传感器时惰性初始化。~~
  **已有结论**：实测 cpu 458ms / 主板 147ms / 内存(SPD) 2332ms / 显卡 171ms /
  存储 133ms。已用「按组惰性启用」（`enable_sensors` + `sensor_groups`）应对；
  内存组只在总览实时卡片需要 DIMM 温度时才开，且采样线程先发 psutil 帧，
  不让 2.3 秒的 SPD 打开拖住曲线。


## 读不到温度时的排查顺序（0.8.1）

界面上「温度需 PawnIO 驱动」这类提示来自 `utils/lhm/driver_status.py`
（读注册表 `SYSTEM\CurrentControlSet\Services\PawnIO`，**不跑子进程**，
不拖慢启动）：

| 显示 | 含义 | 处理 |
|---|---|---|
| 温度需 PawnIO 驱动 | 注册表里没有 PawnIO 服务，或 `.sys` 已不在 | 一般不会出现：EXE 会在首次启动静默安装；持续出现就导出 JSON 看 `sensor_diagnostics` |
| 温度需启动 PawnIO 驱动 | 驱动装好了，但服务当前没在运行（被禁用，或按需启动还没被 LHM 加载） | 导出 JSON 看 `pawnio_service_disabled` / `pawnio_service_state`；被禁用（Start=4）就修正启动类型后重启 |
| 温度传感器不可读 | 驱动正常在运行，但这块板/这颗 U 的传感器不支持 | 看导出 JSON 的 `sensor_diagnostics` |
| 需管理员权限 | 非管理员运行（传感器需提权） | 用带 manifest 的 EXE |

导出 JSON 里含 `sensor_diagnostics`：`pawnio_installed` / `pawnio_running` /
`pawnio_service_disabled` / `pawnio_service_state` / `dotnet_runtime`，
远程排查直接看这几项即可。

> 0.9.2 修正：`pawnio_running()` 以前只看 `Start != 4`，装好但服务没加载时
> 会误报「正在运行」，于是提示错成「温度传感器不可读」。现在用
> `advapi32.QueryServiceStatus` 查真实状态（ctypes，不启动子进程）。

### 驱动是怎么装上的（0.9.0）

`utils/lhm/driver_install.py` 在采样线程开头调用 `ensure_installed()`：

1. 已装（`.sys` 在）且未被禁用 → 直接返回（0 开销；服务是否已加载不影响，
   PawnIO 是 `Start=3` 按需启动）；
2. 未装 / 残留（`partial`）→ 从 `_MEIPASS/assets/pawnio/` 取出内嵌安装器，
   校验 SHA256，解压到临时目录，静默执行 `-install -silent`（结束后 `rmtree` 清临时目录）；
3. 装完重新检查注册表 + `.sys`，随后照常打开 LHM 会话。

安装器返回码：`0` 成功 / `183` 已存在 / 其他失败（会记日志并在卡片提示）。

## 版本时间线（LHM 接入相关）

| 版本 | 关键变化 |
|---|---|
| 0.4.0 | 总览内存卡改实时监控（DIMM 温度） |
| 0.4.1 | 内存无温度时说清原因，不再一律「需管理员权限」 |
| 0.5.0 | **CPU 风扇自动识别**（`fan_pick.py`）；主板详情页加实时传感器 |
| 0.5.1 | 修 .NET 运行时版本选择（不再取"最高版本"） |
| 0.6.0 | 尝试内嵌 .NET 10（后于 0.7.0 取消） |
| 0.7.0 | **换回 .NET Framework 4.8 + net472 资产**，EXE 回到 57MB |
| 0.8.0 | 性能：`refresh_values` / 骨架缓存 / 按硬件刷新；采集并行；启动懒加载 |
| 0.8.1 | 驱动缺失提示（`driver_status.py`）；内存卡片文案分档 |
| 0.9.0 | **PawnIO 安装器内嵌 EXE，首次启动静默安装** |
| 0.9.1 | 总览主板卡片加 BIOS 出厂日期 |
| 0.9.2 | 修快速刷新 min/max 陈旧、骨架校验偏弱、热插拔硬件不刷新；`pawnio_running()` 改查真实服务状态；无 ImagePath 不再算已装；安装临时目录清理 |

## 相关文件

| 文件 | 作用 |
|---|---|
| `utils/lhm/loader.py` | 运行时选择（netfx 默认 / coreclr 回退）、DLL 目录 |
| `utils/lhm/session.py` | Computer 生命周期、快照、`refresh_values(_for)`、`refresh_hardware` |
| `utils/lhm/fan_pick.py` | CPU 风扇判定（三档判据 + 置信度） |
| `utils/lhm/memory_info.py` | DIMM 温度提取、`count_dimm_nodes`、`has_dimm_temperature_sensor` |
| `utils/lhm/driver_status.py` | PawnIO 安装/运行状态（注册表 + `.sys` 存在性） |
| `utils/lhm/driver_install.py` | 内嵌安装器：检测 → 哈希校验 → `-install -silent` |
| `utils/lhm/runtimes/` | net472 托管 DLL（含三个 BCL 补丁包） |
| `assets/pawnio/` | 官方安装器（原样分发，见该目录 README） |

## 传感器命名兜底与掉线清零（0.9.3 之后）

**命名不能写死**。旧实现用 `snapshot.first_value("cpu", "Temperature", "CPU Package")`
（全等匹配），名字对不上的平台温度/功耗永久空白，还会把原因误导成「缺驱动」。

现在 `gui/live_cpu.py::_cpu_sensor()` 的取值顺序：

1. `CPU Package`（Intel / 多数平台的标配名）；
2. 已知的其它命名：`Core (Tctl/Tdie)`、`Core (Tctl)`、`CPU Total`、`Package`、
   `Package Power`、`Core Power (SMU)`；
3. cpu 类别下第一个**非阈值**读数（阈值 = 名字里含 `warning` / `critical` /
   `threshold` / `limit`）。

命中的传感器名会随 payload（`temp_source` / `power_source`）交给界面，
不是 `CPU Package` 时如实标注来源。

**掉线必须清零**：采样线程的缓存原来「只在有值时覆盖」，传感器一旦掉线
（驱动被停、外接盘拔出、LHM 某节点 `Accept` 报错）就会一直显示旧值。
现在读取失败立即把传感器项清成 `None`，单帧读不到连续 `STALE_SENSOR_FRAMES=2` 帧也清零；
界面侧同步改成「键存在就赋值（含 `None`）」。

**存储选盘**用 `utils/lhm/storage_live.py::pick_disk()`：归一化完全相等 → 互相包含 →
总容量（`Data` / `Total Space`，±5%）二次确认 → 仍多个则标 `ambiguous`；
匹配不上时返回 `matched=False`，界面标注「非系统盘」，不冒充系统盘。

