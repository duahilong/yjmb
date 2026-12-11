"""
utils/lhm/driver_status.py - 传感器可读性诊断

CPU 温度/功耗、主板 SuperIO、DIMM 温度这类传感器要经过内核驱动读 MSR / SMBus：

- **PawnIO**（LibreHardwareMonitor 0.9.x 用的驱动，开源、有签名）：
  没装时 LHM 仍能加载，但上述传感器**全部读不出来**（返回 null）。
  典型症状就是总览里处理器卡片只有 ``0 W``、没有温度。
- 判断方式用注册表 + 服务状态，**不启动子进程**（GUI 启动路径上不能有
  ``sc query`` 这种 100ms 级的调用，还得处理黑框）。
"""
from __future__ import annotations

import os

_SERVICE_KEY = r"SYSTEM\CurrentControlSet\Services\PawnIO"


def pawnio_installed() -> bool:
    """PawnIO 驱动是否**真的**还在（不只是注册表里有个残留项）。

    实测坑：`PawnIO_setup.exe -uninstall -silent` 返回 0，但
    `HKLM\\SYSTEM\\CurrentControlSet\\Services\\PawnIO` 这个键**不会删掉**，
    `ImagePath` 仍指向 .sys，而 **`PawnIOLib.dll` 留在 Program Files 也不会被删**
    （实测：uninstall 后 `PawnIOLib.dll` 仍在，只有 DriverStore 里的 .sys 被移除）。
    所以判断依据必须是 **.sys 文件在不在**，既不能只看注册表，也不能看
    Program Files 目录。
    """
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SERVICE_KEY) as key:
            try:
                image_path, _ = winreg.QueryValueEx(key, "ImagePath")
            except OSError:
                return True  # 没有 ImagePath 的键视为存在（保守）
        path = str(image_path).strip().strip('"')
        if path.lower().startswith("\\??\\"):
            path = path[4:]
        if path.lower().startswith("\\systemroot\\"):
            path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), path[12:])
        if os.path.isabs(path):
            # 关键：.sys 真在才算装了（残留键+残留 dll 都不算）
            return os.path.isfile(path)
        return True
    except OSError:
        return False
    except Exception:  # pragma: no cover - 权限异常等
        return False


def pawnio_running() -> bool:
    """PawnIO 驱动服务是否正在运行（运行中才真的能读传感器）。"""
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SERVICE_KEY) as key:
            # Start: 0 boot / 1 system / 2 auto / 3 demand / 4 disabled
            start, _ = winreg.QueryValueEx(key, "Start")
        return int(start) != 4 and pawnio_installed()
    except Exception:
        return False


def install_state() -> str:
    """``absent`` / ``partial`` / ``installed`` —— 供安装器判断要不要重装。

    ``partial``：注册表键还在，但 DriverStore 里的 .sys 已经没了（卸载残留）。
    这种情况安装器**允许**重新安装（它只在 .sys 存在时报 183）。
    """
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SERVICE_KEY):
            pass
    except OSError:
        return "absent"
    except Exception:
        return "absent"
    return "installed" if pawnio_installed() else "partial"


def sensor_hint() -> str:
    """给界面用的一句话：为什么读不到温度类传感器。"""
    if not pawnio_installed():
        return "温度需 PawnIO 驱动"
    if not pawnio_running():
        return "温度需启动 PawnIO 驱动"
    return "温度传感器不可读"


def diagnostics() -> dict:
    """诊断快照（导出 JSON / --debug 用）。"""
    return {
        "pawnio_installed": pawnio_installed(),
        "pawnio_running": pawnio_running(),
        "dotnet_runtime": os.environ.get("PYTHONNET_RUNTIME", ""),
    }
