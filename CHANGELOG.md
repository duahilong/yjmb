# Changelog

## [0.4.0] - 2026-12-10

### Added

- **总览「内存」卡片改为实时监控**，与处理器卡片同一套样式：
  大数字 = 内存占用百分比（`psutil.virtual_memory()`，每秒，免费）、
  右上角 = **每根内存条的 DIMM 温度**（有几根显示几根，`30.5 °C · 29.2 °C`）、
  底部 = 60 点占用曲线。容量/通道信息仍在左侧「核心硬件」列表。
- `utils/lhm/memory_info.py`：`extract_dimm_temps()` / `extract_memory_load()`。
  **只有名字形如 `DIMM #0` 的才是真实读数**，`Thermal Sensor High Limit`、
  `Temperature Sensor Resolution` 之类阈值/分辨率必须过滤，否则会出现
  55 °C / 85 °C / 0.25 °C 这种假温度。
- 采样线程新增 `memory` 组：DIMM SPD 打开约 2.3 秒（一次性），
  之后每次 refresh 只多约 30ms；打开期间**先发一帧只有 psutil 的采样**，
  避免曲线一片空白。

### Changed

- `LiveCpuWorker` 的 payload 增加 `memory_load` / `memory_temps` / `sensors_ready`。

### Verified

- 管理员实机：占用 41%，`DIMM #0` 30.5 °C、`DIMM #2` 29.25 °C，8 次采样 7 次有温度。
- 282 测试通过（新增 `test_memory_card.py` 13 项）。

## [0.3.2] - 2026-12-10

### Changed

- **空间不够时改为折行，不再用省略号**。上一版用 ElidedLabel 把
  「46 °C · 1327 RPM · 38 W」截成「46 °C · 1327 RP…」，但实测卡片里
  是有地方的：182px 高 = 边距 20 + 间距 10 + 标题 24 + 数值 46 + 曲线 80，
  而曲线最小只需 46px——把标题行从 1 行撑到 2 行（+16px）后曲线仍有 52px。
  因此删掉 ElidedLabel，改为在标题行内按可用宽度折行，文字完整保留。
  - 曲线最小高度 56 → 38（缩放后 46），给两行标题让位
  - 宽卡（≥331px）仍是单行，曲线拿回 80px

## [0.3.1] - 2026-12-10

### Fixed

- **处理器卡片比其它卡宽、且窄窗压不下去**：根因是右上角那串
  「温度 41 °C · 风扇 1318 RPM · 30 W」用普通 `QLabel`，它的
  `minimumSizeHint` 等于整段文字宽度——栅格必须容纳这张卡的最小宽度，
  所以它被撑宽；窗口变窄时也降不下来。
  - 新增 `ElidedLabel`：最小宽度 0，超长时自绘省略号；**不改 widget 文本**，
    否则 sizeHint 会跟着省略结果一起变小（会越缩越小，最后只剩「…」）。
  - 四张卡统一 `setMinimumWidth`，栅格按 stretch 均分后宽度一致（实测差 0~1px）。
  - 右上角文案改紧凑：`46 °C · 1327 RPM · 38 W`，1440 宽度下可完整显示。

### Changed

- `ResponsiveGrid` 新增 `even_columns`：4 张卡只在 4 列 / 2 列之间切换，
  避免 3+1 那种落单排列；阈值调整为最小项宽 230。

## [0.3.0] - 2026-12-10

### Fixed

- **窄窗口下总览被挤压**：窗口变窄时四张指标卡被压到 208px，「11.0 GB」折成
  两行、存储卡被裁到边缘，右侧面板文字溢出。现在按可用宽度自动换行：
  - 指标卡：4 列 → 3 列（内容宽 <1300）→ 2 列（<900）
  - 左右面板：2 列 → 1 列上下堆叠（<约 800）
  - 实测窗宽 820/1000 → 指标 2 列 + 面板 1 列；1200 → 3 列；1440/1900 → 4 列

### Added

- `gui/components.py`：`ResponsiveGrid`（按宽度决定列数的栅格，列数不变时
  不重排，避免闪烁）。
- `tests/test_responsive_layout.py`（5 项）、`tools/probe_card_size.py`
  （量各宽度下的实际卡片尺寸）。
- 窄窗口截图 `prototypes/windows11/out/15-cpu-live-light-narrow.png`。

## [0.2.9] - 2026-12-10

### Changed

- **总览 CPU 卡片重新排版**：温度 / 风扇 / 功耗移到卡片右上角（与标题同排），
  腾出的纵向空间全部给占用曲线——曲线从固定 40px 变为弹性撑满，
  实测高度约 90px，起伏更容易看出趋势。
- `MetricCard` 新增 `meta_in_header`；`Sparkline` 新增 `fill_height`。

## [0.2.8] - 2026-12-10

### Changed

- **总览「处理器」卡片改为实时监控**：占用百分比（大数字）+ 温度 / 风扇 /
  功耗（副标题）+ 60 点占用曲线（底部面积图），替换原来静态的
  「24 核 · 24 线程 · 1.69 GHz」。核心/线程/频率仍可在左侧「核心硬件」列表看到。
- 占用用 `psutil` 每秒采样（1~5ms）；温度/风扇用 LHM 每 3 秒刷新一次
  （实测 refresh 稳定 375ms，1Hz 会吃掉近 40% 单核）。
- 采样线程只在总览页运行；`start_collect()` 前先停，避免与采集批次同时
  持有两个 LHM Computer。

### Added

- `gui/live_cpu.py`：`LiveCpuWorker`（QThread）+ 全局起停接口。
- `gui/components.py`：`Sparkline`（无坐标轴的极简面积图）、`MetricCard(chart=True)`。
- `tests/test_live_cpu.py`（11 项）、`tools/bench_live_refresh.py`、
  `tools/verify_live_cpu.py`、`prototypes/windows11/capture_live_cpu.py`。

### Verified

- 管理员实机：9 秒 7 个采样点，温度 46~47 °C、风扇 1363~1400 RPM、
  功耗 40~45 W 全部有值；无权限时副标题显示「温度/风扇需管理员权限」。
- 257 测试通过。

### Known

- 深色主题的该卡片未单独截图验证：离屏渲染切主题不稳定（浅/深结果互换）。
  卡片颜色全部取自 `theme.P`，实际切换主题会跟随。

## [0.2.7] - 2026-12-10

### Changed

- **GUI 版改为自动提权**：`build/hwinfo.spec` 设 `uac_admin=True`，manifest 变成
  `requireAdministrator`，双击即请求管理员权限，Python 侧无需改动。
  - 本机实测（`ConsentPromptBehaviorAdmin=0`）：静默提权、无弹窗，
    启动轨迹 `admin=True`，主窗口显示 735ms（提权前 726ms，无可感知开销）。
  - 默认 Windows 设置下仍会出现一次 UAC 确认框 —— 这是系统行为，无法绕过。
  - `HWInfoCLI.exe` 保持 `asInvoker`，脚本调用不被 UAC 打断。
- **传感器组拆分**：新增 `lhm.sensor_groups`（默认 `["gpu"]`）与
  `lhm.memory_spd`（默认 `false`）。`groups` 只用于静态信息，`sensor_groups`
  单独控制传感器开销。

### Measured

管理员模式逐组实测（`tools/bench_admin_lhm.py`）：

| 组 | open | refresh | 内容 |
|---|---|---|---|
| cpu | 458 ms | 406 ms | 51 个 CPU 温度/功耗/频率 |
| motherboard | 147 ms | 8 ms | 7 温度 + 8 风扇 + 14 电压 |
| **memory（DIMM SPD）** | **2332 ms** | 33 ms | 内存时序与温度 |
| gpu | 171 ms | 78 ms | 38 个传感器 |
| storage | 133 ms | 33 ms | 2 块盘 SMART |

结论：**瓶颈是 memory 组（2.3 秒），不是 storage**。因此 SPD 默认关闭，
传感器组默认只开 gpu。

### Added

- `tools/bench_admin_lhm.py`（提权下逐组基准）、`tools/inspect_manifest.py`
  （核对 EXE 的 manifest 与子系统）。

## [0.2.6] - 2026-12-10

### Changed

- **GPU 负载与显存改由 LHM 提供**：`负载_百分比`、`显存使用_MB` 取自 LHM 的
  `Load/GPU Core` 与 `SmallData/GPU Memory Used`；`显存_MB` 在原值不可用时由
  `GPU Memory Total` 补齐。pynvml 降级为兜底（只填空值，不覆盖 LHM 读数）。
- 采集类别含 `gpu`（或 `sensors`、或全量）时，LHM 会话以 `enable_sensors=True`
  打开，读取传感器。

### Added

- `utils/lhm/gpu_info.py`：GPU 名称归一化、PCI 标识提取、指标抽取与三级配对
  （名称 → PCI → 同厂商唯一候选；多候选一律放弃，避免串号）。
- `tests/test_lhm_gpu.py`（17 项）：配对、语义等价、兜底不覆盖、显存判定。
- `tools/probe_gpu_match.py`、`tools/verify_gpu_sources.py`：一次性诊断脚本。

### Notes

- **修正上一轮的判断**：LHM 的 Intel 核显节点没有 `GPU Core` 负载传感器，
  只有 `D3D 3D` 等引擎计数器，语义不同，因此核显的负载/显存使用仍为 `null`，
  不拿 D3D 计数器冒充整体负载。
- 本机全量采集 A/B（LHM 开 vs 关）：1.57s vs 1.58s，无可测差异（并行采集掩盖）。

## [0.2.5] - 2026-12-10

### Fixed

- **双击启动时黑框一闪**。根因是 pythonnet 初始化 coreclr 时，`clr_loader` 用
  `subprocess.check_output` 执行 `dotnet --list-runtimes` 探测 .NET 运行时，
  既无 `CREATE_NO_WINDOW` 也无隐藏 `startupinfo`，在无控制台的 GUI 进程里会分配
  真正的控制台窗口。现于 `import clr` 之前替换该函数，改走
  `utils.subprocess_safe`。
  - 实测：`pythonw` 下直接执行该命令产生 **2 个**可见控制台窗口；
    修复后启动轨迹中控制台窗口事件 **0 次**、未带 flags 的子进程 **0 次**。

### Added

- `utils/startup_trace.py` + `debug.cfg`：启动诊断（阶段时间戳、子进程审计、
  控制台窗口监控、未捕获异常），默认关闭，`HWINFO_STARTUP_TRACE=1` 或
  `debug.cfg` 里 `startup_trace=1` 启用，日志写 `%TEMP%\hwinfo_startup_<时间戳>.log`。
- `tests/test_lhm.py` 新增 3 项 clr_loader 补丁回归测试。

## [0.2.4] - 2026-12-10

### Added

- `utils/subprocess_safe.py`：子进程统一入口，强制 `CREATE_NO_WINDOW |
  CREATE_NEW_PROCESS_GROUP` 与隐藏 `startupinfo`，杜绝 GUI 版 EXE 启动
  子进程时弹出控制台窗口（黑框一闪）。
- `tests/test_subprocess_safe.py`（9 项），含**回归守卫**：扫描全项目，
  发现直接调用 `subprocess.run/Popen/call/check_output` 即失败。

### Changed

- `utils/powershell.py` 改为复用 `subprocess_safe`，不再自行拼接
  `creationflags`，避免两套实现漂移。

### Notes

- 对照实测（pythonw 模拟无控制台父进程调用 netsh）：不带 flags 出现
  5~6 次可见 `PseudoConsoleWindow`；经封装后 0 次。

## [0.2.3] - 2026-12-10

### Added

- LHM 惰性刷新：`LhmSession(enable_sensors=False)` 为默认，不开启硬件组、
  不遍历硬件树，只读 `Open()` 阶段已填充的 SMBIOS。本机 `Open()` 从
  391~592ms 降到 10~11ms。
- 打包自检入口：`HWINFO_VERIFY_LHM=1` 时进程只跑 LHM 加载验证后退出，
  结果写入 `%TEMP%\hwinfo_lhm_verify.json`（`HWINFO_VERIFY_OUT` 可覆盖）。
  用于验证 `console=False` 的单文件 EXE 里 pythonnet + coreclr 是否可用。
- `build/hwinfo-cli.spec`：控制台变体 `dist/HWInfoCLI.exe`，便于在终端
  直接跑 `--debug` / `--json` 排查问题。
- CLI `--debug` 新增 LHM 诊断行（运行时/DLL 目录/会话状态/权限/耗时）。

### Verified

- **单文件 EXE 打包验证通过**：`frozen=true` 环境下 DLL 加载、`Computer.Open`、
  SMBIOS 读取（主板/BIOS/CPU/2 条内存）、传感器遍历（162 个传感器）全部成功。
- EXE 体积 52.42 MB（0.2.0 为 48.20 MB）。

## [0.2.2] - 2026-12-10

### Changed

- **CPU 采集改为先 LHM 后 WMI**：名称、插槽、核心数、线程数四项由
  LibreHardwareMonitorLib 的 SMBIOS 提供，读不到时自动回退 WMI。
  其余字段（厂商、架构、基础频率、缓存、指令集、虚拟化、负载）保持原实现，
  原因见 `docs/lhm-integration.md` 的字段判定表。
- 采集批次共用一个 LHM 会话（`utils/lhm/provider.py`）：`Open()` 昂贵，
  不允许各 collector 各自打开。

### Fixed

- pythonnet 每次新建 `IVisitor` 实现类会抛
  `Duplicate type name within an assembly`，导致之后所有 `Computer` 构造失败。
  Visitor 改为全局只注册一次。

### Added

- `utils/lhm/provider.py`、`tests/test_lhm_provider.py`（11 项）。

## [0.2.1] - 2026-12-10

### Added

- LibreHardwareMonitorLib 接入层 `utils/lhm/`：托管 DLL 加载、`LhmSession` 生命周期、
  归一化快照 `LhmSnapshot`、传感器类型与单位换算。**尚未接入任何 collector 或页面**，
  现有采集行为不变。
- `config/default.yaml` 新增 `lhm` 段：`enabled`、`fallback_to_wmi`、`groups`、`open_timeout`。
- 打包配置纳入 `utils/lhm/runtimes` 与 `clr` 隐式导入。
- 依赖 `pythonnet>=3.0.3`。
- 文档 `docs/lhm-integration.md`、`utils/lhm/runtimes/README.md`。
- 测试 `tests/test_lhm.py`（25 项，含真实会话的跳过保护）。

### Notes

- LHM 需要 .NET 10 运行时与 coreclr，DLL 必须平铺；单文件 EXE 加载尚未验证。
- 非管理员下读取不到存储节点与 CPU 温度，见 `docs/lhm-integration.md`。

## [0.2.0] - 2026-12-06

### Added

- Windows 11 / Fluent 2 风格 GUI：左侧导航、顶部命令栏、总览、类别详情、设置、关于。
- 多设备总览：逐条显示内存、逐张显示显卡/网卡、逐块显示磁盘、逐台显示显示器。
- 浅色 / 深色 / 跟随系统主题，紧凑 / 标准 / 大三档密度。
- 全局搜索、JSON 导出、复制摘要、键盘快捷键。
- 明暗主题与系统字体显式注册，避免打包环境缺字。
- `config/default.yaml` 纳入 EXE 打包资源。
- `hwinfo` 命令入口与 setuptools 包发现配置。

### Changed

- GUI 默认字体升级为 15px 正文、30px 标题/指标。
- 设置由对话框改为完整页面，保存失败会明确提示。
- GUI 关窗时等待采集线程结束，避免 `QThread: Destroyed while thread is still running`。
- CLI 采集失败时返回非零退出码，便于自动化。
- 版本号从 `0.1.0` 升级到 `0.2.0`。

### Fixed

- 修复 PySide6 6.9 下 `QShortcut` 导入位置与 `QToolButton.setIconSize` 参数问题。
- 修复离屏/打包环境 Qt 找不到系统中文字体导致方框的问题。
- 修复旧画板接口与新版 GUI 集成测试不一致。
- 修复深色系统主题下标题栏/导航/卡片颜色混搭：主题在页面创建前加载，并同步 Qt Palette 与 Windows 深色标题栏。
- 修复总览嵌套滚动和设备行宽为 0 导致行高膨胀：改为单层滚动、紧凑双栏，所有 9 类和示例设备可在 1440×900 一屏显示。
- 默认主题改为跟随 Windows 系统。
- 修复切换标签/刷新时大量 Qt 控件闪现：重绘清理旧控件不再调用 `setParent(None)`，避免旧控件临时变成顶层 Windows 窗口。
- 统一总览四张指标卡高度，解决卡片大小不一致。
- 主板芯片组指标改为简短摘要（如 Intel Z790 / Intel LPC / eSPI），完整名称保留在详细信息中。
- 修复详情页属性组被压缩、内容画到卡片外的问题；滚动区现在按真实内容高度展开。
- 总览页移除显示器分组，左侧导航与显示器详情页保留。
- 修复内存/存储指标卡文字被固定高度压缩：MetricCard 高度统一为 152px，并压缩内部间距。
- 主板芯片组改为优先使用 pci.ids 设备名 + 主板型号推断，真实采集结果从 LPC/eSPI 控制器名称修正为 Intel Z790；总览不再重复显示芯片组。
- 内存设备名称格式化为“通道 A / 通道 B + 厂商 + 型号”，详情页同步使用通道名称。
- 总览页移除“本机 · 主机名”标题，保留主板/系统摘要与采集状态。
- 左侧导航栏宽度由约 240px 缩小到 184px，扩大硬件信息展示区域。

### Verification

- `python -m pytest -q`：**177 passed**（新增标签切换不产生顶层窗口、指标卡等高、芯片组摘要与采集归一化、内存通道名称回归测试）。
- `python -m compileall -q gui config core collectors formatters cli utils main.py`：通过。
- PyInstaller 6.12.0 单文件构建成功：`dist/HWInfo.exe`。
- EXE 启动冒烟：主窗口标题 `HWInfo - Windows 硬件检测工具`，进程响应正常，可正常关闭。
- 最终 EXE：50,540,933 字节，SHA256 `705AA145A844F1C1C826889998EDC8D8F1991A9F401F62A8B2148F8B940B752C`。
- 弹窗回归：EXE 刷新前后可见顶层窗口数量始终为 1。
