# LibreHardwareMonitorLib 技术调研与接入指南

[LibreHardwareMonitorLib](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) 是开源硬件监控项目 Open Hardware Monitor 的活跃社区分支，专注于 Windows 平台下的实时硬件传感器读取与风扇调速控制。本文档整理了该库的基础档案、驱动依赖变化、核心对象模型、数据覆盖维度、技术栈接入方式及与系统原生 WMI 的职责边界。

## 1. 基础档案与环境支持

| 项目 | 说明 |
| :--- | :--- |
| **开源协议** | **MPL 2.0**（Mozilla Public License 2.0），免费且支持商业闭源集成；仅修改库本身源码时需开源修改部分，业务代码无需开源 |
| **NuGet 包名** | [`LibreHardwareMonitorLib`](https://www.nuget.org/packages/LibreHardwareMonitorLib/)（稳定版 `0.9.6`，预览版已迭代至 `0.9.7-pre` 系列） |
| **支持运行时** | `.NET Framework 4.7.2+`、`.NET Standard 2.0`、`.NET 8.0`、`.NET 10.0` |
| **目标平台** | Windows（核心传感器依赖 Windows 内核与硬件接口） |
| **权限要求** | 完整读取主板、CPU 温度/功耗等底层传感器需以**管理员身份（Administrator）**运行 |

## 2. 底层驱动机制变化（WinRing0 → PawnIO）

早期版本依赖 `WinRing0` 驱动访问底层硬件寄存器，但由于历史安全漏洞问题（[GitHub Issue #1660](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/issues/1660)），Windows Defender 及主流杀毒软件已普遍拦截 `WinRing0`。

新版 LibreHardwareMonitorLib 已切换至开源签名驱动 **[PawnIO](https://www.capframex.com/news/detail/New%20version%201.7.8)**：

- **依赖 PawnIO 驱动的传感器**：CPU 温度与功耗、主板（SuperIO / EC）传感器、内存温度与详细时序。
- **无需驱动即可读取的数据**：显卡（GPU）、硬盘（Storage 容量与部分 SMART）、网卡（Network 吞吐）、内存占用率（Memory）。
- **打包与分发建议**：
  - 向终端用户分发时，建议在安装包内集成 PawnIO 驱动安装，或引导用户通过 `winget install PawnIO` 安装。
  - 主程序建议编译为 **x64** 架构（早期 PawnIO 在 x86 宿主下存在[兼容性问题](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/issues/1895)）。

## 3. 核心对象模型与调用流程

库内部采用 **`Computer` → `IHardware` → `SubHardware` → `ISensor`** 的树状结构，标准调用生命周期为：按需开启采集开关 → 打开硬件句柄 → 通过 Visitor 遍历更新 → 读取传感器值 → 退出释放资源。

### 3.1 核心接口与类

- **`Computer`**：顶层管理对象，提供 `IsCpuEnabled`、`IsGpuEnabled`、`IsMotherboardEnabled`、`IsMemoryEnabled`、`IsStorageEnabled`、`IsNetworkEnabled`、`IsControllerEnabled`、`IsBatteryEnabled` 等布尔属性。建议仅开启需要的模块，以降低轮询开销与初始化耗时。
- **`Open()` / `Close()`**：`Open()` 初始化驱动与硬件连接；程序退出前**必须调用 `Close()`** 释放资源。
- **`IVisitor`（`UpdateVisitor`）**：实现 `VisitComputer`（调用 `computer.Traverse(this)`）和 `VisitHardware`（调用 `hardware.Update()` 并递归更新 `SubHardware`）。每次刷新周期执行 `computer.Accept(updateVisitor)`。
- **`IHardware`**：表示单个硬件实体，核心属性包括 `Name`（型号名称）、`HardwareType`（硬件大类）、`Sensors`（传感器集合）及 `SubHardware`（子硬件，如主板下的 `SuperIO`）。
- **`ISensor`**：表示单个监控指标，核心属性包括 `Name`（传感器名称）、`SensorType`（传感器类型）、`Value`（当前瞬时值，可能为 `null` 或 `NaN`）、`Min` / `Max`（运行期极值）、`Values`（带时间戳的采样序列）以及 `Control`（用于风扇 PWM 调速写入）。
- **`computer.GetReport()`**：生成包含硬件树、SMBIOS 基础信息及传感器读数的纯文本诊断报告。

## 4. 数据覆盖维度

### 4.1 支持的硬件大类（13 类 `HardwareType`）

依据源码 [`HardwareType.cs`](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/blob/master/LibreHardwareMonitorLib/Hardware/HardwareType.cs) 与 `Computer` 配置项：

| 类别 | `HardwareType` 枚举值 | 说明 |
| :--- | :--- | :--- |
| **核心计算与主板** | `Cpu`、`Motherboard`、`SuperIO`、`EmbeddedController` | Intel / AMD 处理器、主板、主板监控芯片、笔记本/主板 EC 控制器 |
| **显卡与内存** | `GpuNvidia`、`GpuAmd`、`GpuIntel`、`Memory` | 独显与核显、物理内存与虚拟内存 |
| **存储与网络** | `Storage`、`Network` | HDD / SSD / NVMe 硬盘、有线与无线网卡 |
| **外设与供电** | `Cooler`、`Psu`、`Battery` | USB/HID 水冷与风扇控制器、数字电源、笔记本电池（新版另支持 `PowerMonitor`） |

### 4.2 支持的传感器维度（20 种 `SensorType`）

依据源码 [`ISensor.cs`](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor/blob/master/LibreHardwareMonitorLib/Hardware/ISensor.cs)：

| 分类 | `SensorType` 枚举值 | 常用单位 | 典型采集指标 |
| :--- | :--- | :--- | :--- |
| **热电与性能** | `Temperature`、`Load`、`Clock`、`Voltage`、`Current`、`Power`、`Frequency`、`Factor` | °C、%、MHz、V、A、W、Hz、无量纲 | CPU 单核/封装温度与负载、核心/显存频率与倍频、各路电压、封装/整卡功耗、总线频率 |
| **散热与环境** | `Fan`、`Control`、`Flow`、`Noise`、`Conductivity`、`Humidity` | RPM、%、L/h、dBA、µS/cm、% | 风扇/水泵转速、PWM 控制百分比、水冷流速与电导率、噪声、湿度 |
| **存储与吞吐** | `Data`、`Throughput`、`Level` | B（可换算 GB）、B/s、% | 内存/显存已用与可用容量、SSD 累计写入量、硬盘读写速率、网卡上下行速度、SSD 健康度与电池电量百分比 |
| **时序与能耗** | `TimeSpan`、`Timing`、`Energy` | Seconds、ns、mWh | 电池预计续航、运行时长、硬件/内存延迟、电池设计容量与当前满充容量 |

## 5. 数据边界与互补方案（配合 WMI）

LibreHardwareMonitorLib 本质上是**实时动态传感器监控库**，并非硬件规格数据库。开发包含“硬件型号 + 详细参数 + 实时温度/使用率”的完整小工具时，建议采用以下职责划分：

| 数据维度 | 负责组件 | 具体覆盖内容 |
| :--- | :--- | :--- |
| **实时动态指标** | **LibreHardwareMonitorLib** | 温度、使用率、实时频率、功耗、电压、风扇转速、网卡/硬盘实时吞吐、运行期极值 |
| **静态详细规格** | **Windows 原生 WMI / SMBIOS** | CPU 架构/步进/L1-L3 缓存（`Win32_Processor`）、主板厂商与 BIOS 版本（`Win32_BaseBoard` / `Win32_BIOS`）、内存条槽位/容量/标称频率/厂商（`Win32_PhysicalMemory`）、显卡驱动版本与显存规格（`Win32_VideoController`）、硬盘序列号与接口类型（`Win32_DiskDrive`） |

## 6. 跨语言与常见桌面端架构选型

- **C# / .NET 原生界面（WPF / Avalonia / WinUI 3 / WinForms）**：直接引用 `LibreHardwareMonitorLib` NuGet 包，无跨进程序列化开销，开发与维护成本最低。
- **Python**：使用基于 `pythonnet` 封装的 [`HardwareMonitor`](https://pypi.org/project/HardwareMonitor/)（`pip install HardwareMonitor`），接口结构与 C# 原版一致，同样需要管理员权限与 PawnIO 驱动。
- **Electron / Tauri / Flutter / C++ / Go**：主流方案是由 C# 编写一个无界面的轻量级后台采集守护进程（Daemon/CLI），通过标准输出（stdout）、命名管道或本地 HTTP/WebSocket 定时向前端推送整理后的 JSON 数据。
