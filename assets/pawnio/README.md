# assets/pawnio/README.md

## 这里放什么

`PawnIO_setup.exe` —— LibreHardwareMonitor 需要的 **PawnIO 内核驱动安装器**，
随 `HWInfo.exe` 一起分发，用户**不需要单独安装任何东西**。

## 为什么需要它

CPU 温度/功耗/电压、主板 SuperIO 风扇电压温度、内存 SPD/DIMM 温度都要读 MSR
和 I/O 端口，这是 **ring0（内核态）特权指令**，用户态程序无权执行。
LHM 自己不带驱动，它内部只有 PawnIO 的"模块"资源：

```
LibreHardwareMonitor.Resources.PawnIo.IntelMSR.bin
LibreHardwareMonitor.Resources.PawnIo.IsaBridgeEC.bin
LibreHardwareMonitor.Resources.PawnIo.LpcACPIEC.bin
...
```

驱动本体（`PawnIO.sys` + `PawnIOLib.dll`）必须由系统安装，这正是本文件的作用。

## 版本与来源

| 项 | 值 |
|---|---|
| 版本 | 2.2.0 |
| 下载地址 | <https://github.com/namazso/PawnIO.Setup/releases/download/2.2.0/PawnIO_setup.exe> |
| 大小 | 3,410,960 字节 |
| SHA256 | `1F519A22E47187F70A1379A48CA604981C4FCF694F4E65B734AAA74A9FBA3032` |
| 许可证 | 安装器内置声明：「This installer can be redistributed unmodified」→ **允许原样分发** |
| 上游 | <https://pawnio.eu/> · <https://github.com/namazso/PawnIO> |

**不要修改这个文件**（改名、打包成别的格式、改二进制都不行）：许可证只允许
"原样分发（unmodified）"，而且它是签名的安装器，篡改后签名失效。

## 静默安装协议

从安装器自己的 usage 字符串里拿到的确切参数：

```
Usage: PawnIOSetup.exe [-install] [-uninstall] [-unrestricted] [-debuginfo] [-silent]
```

我们用的调用（由 `utils/lhm/driver_install.py` 执行）：

```
PawnIO_setup.exe -install -silent
```

| 返回码 | 含义 |
|---|---|
| 0 | 安装成功（首次） |
| 183 | `ERROR_ALREADY_EXISTS` —— 已经装过（实测重复执行返回这个） |
| 其他 | 失败，记日志并在界面提示 |

安装后落点：`C:\Windows\System32\DriverStore\FileRepository\pawnio.inf_amd64_*\PawnIO.sys`
+ 注册表 `HKLM\SYSTEM\CurrentControlSet\Services\PawnIO`（`Start=3` 按需启动）。

## 更新驱动

```powershell
# 1. 下载新版（替换版本号）
curl -L -o assets/pawnio/PawnIO_setup.exe `
  https://github.com/namazso/PawnIO.Setup/releases/download/<NEW>/PawnIO_setup.exe
# 2. 更新本文件的版本/大小/SHA256
(Get-FileHash assets/pawnio/PawnIO_setup.exe -Algorithm SHA256).Hash
# 3. 重新打包（spec 会自动带上）
build\build.bat
```

`utils/lhm/driver_install.py` 里固定了期望的 SHA256，**哈希不符会拒绝执行**
（防止被替换/损坏），改版本时记得同步 `EXPECTED_SHA256`。
