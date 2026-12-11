# LibreHardwareMonitorLib 运行时依赖

本目录存放 LHM 0.9.6 的**托管程序集**，全部是 **net472（.NET Framework 4.x）
资产**。所有 DLL 必须平铺在这一层，按 TFM 分子目录会导致依赖解析失败。

## 为什么是 net472（而不是 net10.0）

**为了让用户机器不需要安装任何东西。**

- .NET Framework 4.8 是 **Windows 10 / 11 的系统组件**，装机自带；
- net472 资产可被 pythonnet 的 **netfx** 加载器直接加载（实测
  `import clr` 0.43s、`Computer.Open()` 0.48s，比 coreclr 还快）；
- 如果改用 net10.0 资产，就必须让用户安装 .NET 10，或把 ~93MB 运行时
  内嵌进 EXE（单文件每次启动都要解压，首帧从 4.0s 涨到 5.5~6s）。

实测 net472 与 net10.0 在管理员下的传感器数量**完全一致**：

| 组 | net472（netfx） | net10.0（coreclr） |
|---|---|---|
| cpu | 35 / 35 有值 | 35 / 35 |
| gpu | 35 / 35 | 35 / 35 |
| motherboard | 22 / 19 | 22 / 19 |
| memory | 42 / 42 | 42 / 42 |
| storage | 30 / 26 | 30 / 26 |

## 文件清单（来源：NuGet）

| 文件 | NuGet 包 | 说明 |
|---|---|---|
| `LibreHardwareMonitorLib.dll` | `LibreHardwareMonitorLib` **0.9.6**（`runtimes/win-x64/lib/net472/`） | 主库 |
| `BlackSharp.Core.dll` | `BlackSharp.Core` 1.0.7（`lib/net472/`） | 磁盘厂商识别 |
| `DiskInfoToolkit.dll` | `DiskInfoToolkit` 1.1.2（`lib/net472/`） | SMART / 磁盘信息 |
| `RAMSPDToolkit-NDD.dll` | `RAMSPDToolkit-NDD` 1.4.2（`lib/net472/`） | 内存 SPD / DIMM 时序 |
| `HidSharp.dll` | `HidSharp` 2.6.4（`lib/net35/`，net472 通用） | HID 设备 |
| `System.Management.dll` | `System.Management` 4.7.0（`lib/netstandard2.0/`） | WMI 补充（可选） |
| `System.IO.Ports.dll` | `System.IO.Ports` 4.7.0 | 可选 |
| `System.Threading.AccessControl.dll` | 5.0.0 | 可选 |
| `System.IO.FileSystem.AccessControl.dll` | 5.0.0 | 可选 |
| `System.Memory.dll` | 4.5.5（`lib/net461/`） | 可选 |
| `System.Runtime.CompilerServices.Unsafe.dll` | 6.0.0（`lib/net461/`） | 可选 |
| `System.Numerics.Vectors.dll` | 4.5.0（`lib/net46/`） | 可选 |
| `Microsoft.Win32.Registry.dll` | 5.0.0 | 可选 |

标"可选"的几项版本都老于 .NET Framework 4.8 自带的同名程序集，运行时通常会被
系统程序集覆盖。**但"可选"只表示 `loader._OPTIONAL_DLLS` 里缺了不阻止加载**，
不代表删掉一定没事：下面「踩过的坑」2、3 条记录过缺
`System.Runtime.CompilerServices.Unsafe` / `System.Numerics.Vectors` 会直接
`FileNotFoundException` / `TypeLoadException`（在 net10.0 资产上实测）。
这两处说法曾经互相矛盾，**没有人在 net472 资产上逐个删除验证过**，所以结论是：
打包时 13 个 DLL 全部保留，不要因为标了"可选"就删。

### 踩过的坑（换 DLL 时注意）

1. **不能混用 net10.0 资产**：net10 的 `DiskInfoToolkit.ReloadStorages`
   用了 `DefaultInterpolatedStringHandler` 等 .NET 6+ API，
   在 netfx 下报 `TypeLoadException: 未能从程序集 System.Runtime ...`。
2. 缺 `System.Runtime.CompilerServices.Unsafe` → `Computer.Open()` 直接
   `FileNotFoundException`（`SMBios` 构造里用到 `Span<T>`）。
3. 缺 `System.Numerics.Vectors` → GPU 组报
   `TypeLoadException: System.Numerics.Vector`1`（D3D 引擎类型解析）。

## 资产与运行时必须成对（实测）

| 资产 | 运行时 | 结果 |
|---|---|---|
| net472 | .NET Framework 4.x（**默认**） | ✅ 正常 |
| net10.0 | coreclr（.NET 10） | ✅ 正常 |
| **net472** | **coreclr** | ❌ `Method not found: Mutex..ctor(Boolean, String, Boolean ByRef, MutexSecurity)` |
| **net10.0** | **netfx** | ❌ `Could not load type MemoryMarshal` |

第二条是 0.8.1 验证时踩到的：net472 的依赖用了 .NET Framework 独有的
`Mutex` 重载（.NET Core 5+ 已移除），所以**不要**把 `build/dotnet-bundle`
和 net472 资产放一起用。

## coreclr 模式（可选，不推荐）

若目标环境没有 .NET Framework（极少见），可以：

```bash
set HWINFO_DOTNET_RUNTIME=coreclr
python tools/make_dotnet_bundle.py      # 生成 build/dotnet-bundle（~93MB）
set HWINFO_BUNDLE_DOTNET=1
build\build.bat
```

那会把 .NET 10 内嵌进 EXE（+40MB，启动 +1 秒），并把 `runtimes/` 换回
net10.0 资产。`loader.py` 的 coreclr 分支按 LHM DLL 的 TFM 选**最低**的匹配
主版本——**不要**只设 `PYTHONNET_RUNTIME=coreclr`，clr_loader 会选“版本最高
的运行时”，换机器就报 `Failed to create a .NET runtime (coreclr)`。

## 驱动

CPU 温度/功耗、主板 SuperIO、内存 SPD 需要 PawnIO 内核驱动。

**用户不需要手动装**：`HWInfo.exe` 内嵌了官方安装器
（`assets/pawnio/PawnIO_setup.exe`，3.4MB），首次启动时在采样线程里静默安装，
装完同一进程即可读到温度/风扇/DIMM（0.9.0 起）。细节见
[`assets/pawnio/README.md`](../../../assets/pawnio/README.md) 与
`utils/lhm/driver_install.py`。

`winget install PawnIO` 只在**源码运行 / CLI 版**（没有内嵌安装器或没有管理员
权限）时才需要手动执行。没有驱动时 LHM 仍可加载，但上述传感器会读不到
（返回 null），界面会分档说明原因（缺驱动 / 服务未运行 / 权限）。

## 许可证

LibreHardwareMonitorLib 为 **MPL-2.0**：修改库本身源码需开源改动部分，
业务代码无需开源。分发时保留本说明与上游链接
<https://github.com/LibreHardwareMonitor/LibreHardwareMonitor>。
