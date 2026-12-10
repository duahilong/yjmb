# LibreHardwareMonitorLib 运行时依赖

本目录存放 LHM 0.9.6 的**托管程序集**。所有 DLL 必须平铺在这一层，
按 TFM 分子目录会导致依赖解析失败。

## 文件清单（来源：NuGet）

| 文件 | NuGet 包 | 目标框架 |
|---|---|---|
| `LibreHardwareMonitorLib.dll` | `LibreHardwareMonitorLib` 0.9.6 | net10.0（`runtimes/win-x64/lib/net10.0/`） |
| `BlackSharp.Core.dll` | `BlackSharp.Core` 1.0.7 | net10.0 |
| `DiskInfoToolkit.dll` | `DiskInfoToolkit` 1.1.2 | net10.0 |
| `HidSharp.dll` | `HidSharp` 2.6.4 | netstandard2.0 |
| `RAMSPDToolkit-NDD.dll` | `RAMSPDToolkit-NDD` 1.4.2 | net10.0 |
| `System.IO.Ports.dll` | `System.IO.Ports` 10.0.3 | `runtimes/win/lib/net10.0/` |
| `System.Management.dll` | `System.Management` 10.0.2 | `runtimes/win/lib/net10.0/` |
| `System.Threading.AccessControl.dll` | `System.Threading.AccessControl` 10.0.3 | `runtimes/win/lib/net10.0/` |
| `System.Memory.dll` | `System.Memory` 4.6.3 | netstandard2.0 |

## 为什么选 net10.0 资产

- 本机 `dotnet --list-runtimes` 只有 `Microsoft.NETCore.App 10.0.x`，没有 8/9；
  选 net8.0 资产会因为找不到对应运行时直接失败。
- 因此 `utils/lhm/loader.py` 强制使用 `PYTHONNET_RUNTIME=coreclr`，
  pythonnet 的默认 .NET Framework 加载器读不了这批程序集。

## 更新 DLL

```powershell
# 以 LHM 0.9.6 为例，逐个下载 nupkg 后解压，把上表对应路径的 DLL 拷入本目录
Invoke-WebRequest -Uri "https://api.nuget.org/v3-flatcontainer/librehardwaremonitorlib/0.9.6/librehardwaremonitorlib.0.9.6.nupkg" -OutFile lhm.nupkg
```

本机验证过的版本组合就是上表这 9 个文件。**注意**：`System.IO.FileSystem.AccessControl.dll`
在旧方案里被列为必需，实际在 .NET 10 运行时下由共享框架提供，因此没有随包，
`loader._OPTIONAL_DLLS` 把它列为可缺省。

## 驱动

CPU 温度/功耗、主板 SuperIO、内存 SPD 需要 PawnIO 内核驱动：

```powershell
winget install PawnIO
```

没有驱动时 LHM 仍可加载，但上述传感器会读不到（返回 null）。

## 许可证

LibreHardwareMonitorLib 为 **MPL-2.0**：修改库本身源码需开源改动部分，
业务代码无需开源。分发时保留本说明与上游链接
<https://github.com/LibreHardwareMonitor/LibreHardwareMonitor>。