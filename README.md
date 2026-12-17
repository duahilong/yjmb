# HWInfo — Windows 硬件检测工具

类似于「鲁大师」硬件检测功能的轻量级 Windows 工具，采集并展示 8 大类硬件信息（操作系统 / 主板 / CPU / 内存 / 显卡 / 存储 / 网络 / 音频），提供 CLI 命令行与 Windows 11 风格 GUI 桌面应用两种形态。

## 功能

- **8 大类硬件采集**：并行采集，全量耗时约 1.2~1.5s，单模块失败不影响整体
- **LibreHardwareMonitorLib 数据源**：CPU 名称/插槽/核心数/线程数改由 LHM 的 SMBIOS 提供，
  读不到时自动回退 WMI；GPU 的负载/显存优先取 LHM，NVML 作回退
- **总览四张实时监控卡（处理器 / 内存 / 显卡 / 存储）**：大数字是占用百分比
  （`psutil` 每秒采样），右上角叠加传感器读数，底部是曲线
  - 处理器：`46 °C · 1327 RPM · 38 W`（温度 / 风扇 / 功耗；温度不是 `CPU Package` 时标注来源）
  - 内存：`30.5 °C · 29.2 °C`（**每根内存条一个 DIMM 温度**，有几根显示几根）
  - 显卡：`32 °C · 0 RPM · 显存 27%`（核显只有 D3D 计数时标「3D 负载」，不冒充整卡占用）
  - 存储：空间占用率 + **读/写双曲线**（共用自适应纵轴），右上角只放温度
  - 宽度不足时参数折行而非省略；采样只在总览页运行，切页即停
  - 读不到就说清原因：`0 W · 温度需 PawnIO 驱动` / `需管理员权限` /
    `内存条无温度传感器` / `未检测到显卡`（不编造数值、不甩锅权限）
  - **掉线即清零**：传感器一旦读不到就清成占位，不会继续显示几分钟前的旧值
  - **刷新开销压到个位数毫秒**：实时卡片只刷 CPU/主板/内存/显卡（存储单独 6 秒节奏），传感器值走
    骨架缓存，读值帧约 2.4ms；读数超过 1 秒才真做一次硬件刷新
    （详见 [docs/lhm-performance.md](docs/lhm-performance.md)）
- **CPU 风扇自动识别**：SuperIO 风扇只按通道编号命名（`Fan #1`…`Fan #N`），
  程序按「配置覆盖 → 名字含 CPU → 转速波动最大」判定哪路是 CPU 风扇；
  「只有一路在转」不再直接当成 CPU 风扇（可能是机箱风扇或水泵），
  判不出就不显示，不瞎猜（见 [utils/lhm/fan_pick.py](utils/lhm/fan_pick.py)）
- **零安装的传感器驱动**：EXE 内嵌 PawnIO 官方安装器（3.4MB），
  首次启动静默安装，装完同一进程内即可读到温度/风扇/DIMM
- **主板卡片带 BIOS 出厂日期**：`BIOS 5.19（2022-06-17）`，方便判断固件是否该更新
- **响应式布局**：指标卡固定一行四列（窗口最小 960×640 也不折行），左右面板 2 → 1 列按可用宽度换行
- **跨机器兼容**：CPU 温度/功耗不认死名字（`CPU Package` → `Core (Tctl/Tdie)` 等 → 第一个非阈值读数）、
  芯片组只认已知型号（AMD B450 不会被标成 Intel）、显卡分类先去掉商标标记、
  存储选盘按「型号完全相等 → 容量二次确认」并标明「非系统盘 / 同型号第 1 块」
  （详见 [docs/overview-live-cards.md](docs/overview-live-cards.md) §15）
- **性能优化记录**：[docs/性能优化.md](docs/性能优化.md)（界面线程去重复劳动、静态采集瘦身已实施；启动提速待做）
- **已知问题与待办**：[docs/已知问题.md](docs/已知问题.md)（含未处理项与待真机验证清单）
- **多设备总览**：多条内存、多张显卡、多张网卡、多块磁盘逐台显示
- **Windows 11 GUI**：左侧导航、顶部命令栏、双栏硬件分组、类别详情页、Settings 式设置页
- **大字与密度**：紧凑 / 标准 / 大三档密度，默认标准大字，正文 15px
- **主题**：浅色 / 深色 / 跟随 Windows 系统
- **CLI 模式**：美化终端输出、JSON 输出、brief 简洁模式、`--debug` 调试（含 LHM 诊断行）
- **NVIDIA 显卡增强**：通过 pynvml 补充负载 / 显存实时数据
- **离线 PCI ID 数据库**：内置 `data/pci.ids`，品牌翻译不依赖网络
- **显示控制**：配置文件 `config.yaml` 或设置页控制各类别的采集与显示
- **搜索与导出**：`Ctrl+F` 搜索字段或设备，`Ctrl+E` 导出 JSON

## 环境要求

| 项目 | 要求 |
|------|------|
| Python | ≥ 3.10 |
| .NET | **不需要安装**：走 Windows 自带的 **.NET Framework 4.8**（Win10/11 系统组件），LHM 用 net472 资产。不用内嵌运行时、不用装 .NET 10 |
| 驱动 | **无需手动安装**：CPU 温度/功耗、主板 SuperIO、DIMM 温度需要 PawnIO 内核驱动，EXE 已内嵌官方安装器，首次启动静默安装（需管理员，manifest 已声明） |
| 权限 | **GUI 版自动请求管理员权限**（manifest `requireAdministrator`）：CPU 温度、主板传感器、SSD SMART 只有提权后可读。是否弹 UAC 取决于系统策略，见下 |
| 操作系统 | **Windows 10 1809+ / Windows 11 (64-bit)**，WMI 服务正常（PawnIO 驱动要求 RS5+） |
| GUI | PySide6 6.5+ |

> **关于提权**：`dist/HWInfo.exe` 双击即请求管理员权限。若系统策略为
> 「不提示直接提升」（`ConsentPromptBehaviorAdmin=0`），则静默提权、无弹窗；
> Windows 默认设置下会出现一次 UAC 确认框，这是系统行为。
> 控制台版 `HWInfoCLI.exe` 保持普通权限，方便脚本调用（因此读不到温度类传感器）。
> 细节见 [docs/lhm-integration.md](docs/lhm-integration.md)。

> LHM 接入细节、字段判定标准与踩过的坑见 [docs/lhm-integration.md](docs/lhm-integration.md)；
> **启动/刷新/采集的耗时构成与优化手段**见 [docs/lhm-performance.md](docs/lhm-performance.md)。

## 安装

```bash
pip install -r requirements.txt
# 或
pip install -e .
```

安装后可使用：

```bash
hwinfo cpu gpu --json
```

## 使用方法

### GUI（推荐）

```bash
python main.py
# 或双击 dist\HWInfo.exe
```

### CLI

```bash
# 采集并显示全部硬件信息
python main.py all

# 只看指定类别
python main.py cpu gpu memory

# 隐藏某些类别
python main.py all --hide audio,os

# JSON 格式输出
python main.py all --json

# 简洁模式
python main.py all --brief

# 版本 / 调试
python main.py --version
python main.py all --debug

# 指定另一份配置文件（display / collect / output / lhm / fan_mapping 全部生效）
python main.py all --config D:\path\to\config.yaml
```

**退出码**

| 退出码 | 含义 |
|---|---|
| `0` | 采集完成，没有模块报错 |
| `1` | 采集完成，但**至少一个模块报错**（输出仍然完整，错误在 `_错误` / `errors` 里） |
| `2` | 参数错误：类别全部无效 / 被隐藏；`--config` 指定的文件不存在或无法解析 |

配置里的问题（段落类型不对、取值越界等）不会让程序崩溃：出问题的段落/字段会被忽略或回默认值，
并在 stderr 打印一行 `警告：…`。

## GUI 快捷键

| 操作 | 快捷键 |
|---|---|
| 刷新 / 重新采集 | `F5` / `Ctrl+R` |
| 导出 JSON | `Ctrl+E` |
| 搜索 | `Ctrl+F` |
| 设置 | `Ctrl+,` |
| 返回总览 | `Alt+Left` / `Esc` |
| 复制摘要 | `Ctrl+Shift+C` |

## 配置

程序同目录下的 `config.yaml`（无则使用 `config/default.yaml`）：

```yaml
display:
  os: true
  motherboard: true
  cpu: true
  memory: true
  gpu: true
  storage: true
  network: true
  audio: true

collect:
  timeout: 10
  parallel: true

# LibreHardwareMonitorLib 数据源
lhm:
  enabled: true           # false 时完全走原有 WMI 路径
  fallback_to_wmi: true   # LHM 不可用时回退 WMI
  groups: [cpu, motherboard, memory, gpu, storage]
  open_timeout: 15

gui:
  theme: system
  density: standard
  show_empty: false
```

> `on_top` / `zoom` / `show_labels` 三个键已不再被读取（对应功能已移除），写在配置里不会生效；
> 保存设置时它们**不会被删除**（未知键原样保留）。

## 打包为 EXE

```bash
build\build.bat
# 产物: dist\HWInfo.exe（单文件 GUI，约 58 MB）
```

打包包含 `data/pci.ids`、应用图标、`config/default.yaml`、
**`utils/lhm/runtimes/` 下的 13 个 LHM 托管 DLL（net472 资产）**。

**不打包任何 .NET 运行时**：托管库用 .NET Framework 4.x 资产，由 Windows 自带的
.NET Framework 4.8 承载。**PawnIO 驱动安装器（3.4MB）内嵌**，首次启动静默安装。
单文件 EXE 约 58 MB（0.9.2 实测 58,100,036 字节），首次可见约 3.7 秒。

另有控制台变体 `build/hwinfo-cli.spec` → `dist/HWInfoCLI.exe`，
便于在终端直接跑 `--debug` / `--json` 排查问题。

### 打包后自检

GUI 版 `console=False` 没有 stderr，LHM 加载失败会静默回退 WMI，看不出来。
用自检入口确认打包环境里 LHM 是否真的可用：

```powershell
$env:HWINFO_VERIFY_LHM = "1"
$env:HWINFO_VERIFY_OUT = "$env:TEMP\hwverify.json"
.\dist\HWInfo.exe
Get-Content $env:TEMP\hwverify.json
```

正常结果应含 `"ok": true`、`"frozen": true`。

### 启动诊断（排障用）

默认关闭。需要排查启动问题时，在 EXE 同目录放 `debug.cfg`：

```
startup_trace=1
```

或在运行前设 `HWINFO_STARTUP_TRACE=1`。日志写到
`%TEMP%\hwinfo_startup_<时间戳>.log`，包含各阶段时间戳、每个子进程
（命令行 + 是否带 `CREATE_NO_WINDOW`）、以及是否出现控制台窗口。

## 测试

```bash
python -m pytest
# 当前 388 个用例通过
```

覆盖采集解析、GPU 分类、CLI 类别解析、格式化输出、pci.ids、配置、调度、
GUI 组件、多设备总览、详情/设置页、离屏集成链路与导出、
**响应式布局**（列数切换 / even_columns / 折行）、
**实时监控卡**（Sparkline 取值裁剪 / 折行 / 每根内存条温度 / 阈值过滤），
**LHM 接入层**（加载/会话/单位换算/批次共享/黑框补丁），以及
**子进程统一封装**（含全项目直接调用 subprocess 的守卫）。

## 目录结构

```text
main.py          入口（无参数 → GUI，有参数 → CLI）
cli/             CLI 解析与执行
gui/
  shell.py       左侧导航 + 顶部命令栏
  components.py  指标卡、响应式栅格、迷你曲线、设备组、属性组、InfoBar、开关等通用组件
  live_cpu.py    总览实时采样线程（psutil 每秒 + LHM 每 3 秒，只在总览页运行）
  pages/         总览、类别详情、设置、关于
  theme.py       Windows 11 / Fluent 2 主题 token 与 QSS
  worker.py      后台采集线程（并行/顺序由 collect.parallel 决定）
core/            核心调度（CollectorManager、注册表、常量）
collectors/      8 个采集模块
formatters/      输出格式化（terminal / json）
utils/           WMI 封装、pci.ids、注册表、PowerShell、格式化、日志
  lhm/           LibreHardwareMonitorLib 接入层（加载/会话/批次/单位换算）
  lhm/loader.py       运行时选择（默认 .NET Framework，coreclr 可选回退）
  lhm/session.py      Computer 生命周期、@ref 快照、低开销刷新（refresh_values）
  lhm/gpu_info.py     显卡名称归一与 VEN/DEV 匹配
  lhm/memory_info.py  DIMM 温度提取（过滤 SPD 阈值/分辨率）
  lhm/fan_pick.py     CPU 风扇判定（SuperIO 通道 + 转速波动）
  lhm/driver_status.py    PawnIO 驱动状态诊断（读注册表，不跑子进程）
  lhm/driver_install.py   内嵌安装器：检测 → 校验 → 静默安装
  lhm/runtimes/  LHM 托管 DLL（net472 资产，打包必需）
  subprocess_safe.py  子进程统一入口，禁止弹控制台窗口
  startup_trace.py    启动诊断（默认关闭）
  verify_lhm.py       打包后 LHM 自检入口
config/          默认配置
data/pci.ids     PCI ID 离线数据库
build/           PyInstaller 打包配置（GUI / CLI 两个 spec）
tools/           诊断脚本（窗口监控、黑框复现实验、性能基准、.NET 运行时打包）
tests/           单元与 GUI 集成测试
docs/            需求、设计、GUI 规范、后端优化计划、LHM 接入说明、性能基准
assets/pawnio/   PawnIO 驱动安装器（随 EXE 分发，见该目录 README）
debug.cfg        调试开关（startup_trace=1 启用启动诊断）
prototypes/      GUI 视觉原型与草图（不参与打包）
```

## 设计文档

- [LibreHardwareMonitorLib 接入说明](docs/lhm-integration.md)
- [**LHM 性能与运行时基准**](docs/lhm-performance.md)（刷新成本拆解、启动打点、优化手段）
- [总览实时监控卡与响应式布局](docs/overview-live-cards.md)
- [Windows 11 GUI 设计规范](docs/GUI设计规范-Windows11.md)
- [高保真草图与网页预览](prototypes/windows11/README.md)
