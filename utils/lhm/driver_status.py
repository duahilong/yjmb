"""
utils/lhm/driver_status.py - 传感器可读性诊断

CPU 温度/功耗、主板 SuperIO、DIMM 温度这类传感器要经过内核驱动读 MSR / SMBus：

- **PawnIO**（LibreHardwareMonitor 0.9.x 用的驱动，开源、有签名）：
  没装时 LHM 仍能加载，但上述传感器**全部读不出来**（返回 null）。
  典型症状就是总览里处理器卡片只有 ``0 W``、没有温度。
- 判断方式用注册表 + SCM 查询，**不启动子进程**（GUI 启动路径上不能有
  ``sc query`` 这种 100ms 级的调用，还得处理黑框）。

三个概念别混：

| 函数 | 回答的问题 |
|---|---|
| :func:`pawnio_installed` | 驱动的 ``.sys`` 真的还在吗（注册表键 + 文件） |
| :func:`service_disabled` | 服务启动类型是不是被设成了「禁用」（Start=4） |
| :func:`pawnio_running` | 服务**当前**是不是处于运行状态（SCM 查询，不跑子进程） |

PawnIO 默认是 ``Start=3``（按需启动）：装好但还没被 LHM 打开过时，
``pawnio_running()`` 是 ``False`` 而 ``pawnio_installed()`` 是 ``True`` ——
这既不是「没装」也不是「被禁用」，安装器不该因此重装。
"""
from __future__ import annotations

import os

_SERVICE_KEY = r"SYSTEM\CurrentControlSet\Services\PawnIO"

# SCM 常量（advapi32）
_SC_MANAGER_CONNECT = 0x0001
_SERVICE_QUERY_STATUS = 0x0004
_SERVICE_RUNNING = 4


def _open_service_key():
    """打开 PawnIO 服务注册表键；失败返回 ``None``（不抛）。"""
    try:
        import winreg

        return winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _SERVICE_KEY)
    except Exception:
        return None


def _read_image_path() -> str | None:
    """注册表里 PawnIO 服务的 ``ImagePath``；键不存在或没有该值时返回 ``None``。"""
    key = _open_service_key()
    if key is None:
        return None
    try:
        import winreg

        with key:
            try:
                image_path, _ = winreg.QueryValueEx(key, "ImagePath")
            except OSError:
                return None
        return str(image_path)
    except OSError:
        return None
    except Exception:  # pragma: no cover - 权限异常等
        return None


def pawnio_installed() -> bool:
    """PawnIO 驱动是否**真的**还在（不只是注册表里有个残留项）。

    实测坑：`PawnIO_setup.exe -uninstall -silent` 返回 0，但
    `HKLM\\SYSTEM\\CurrentControlSet\\Services\\PawnIO` 这个键**不会删掉**，
    `ImagePath` 仍指向 .sys，而 **`PawnIOLib.dll` 留在 Program Files 也不会被删**
    （实测：uninstall 后 `PawnIOLib.dll` 仍在，只有 DriverStore 里的 .sys 被移除）。
    所以判断依据必须是 **.sys 文件在不在**，既不能只看注册表，也不能看
    Program Files 目录。

    键存在但**没有 ImagePath** 同样按「没装」处理：读不到驱动文件路径就无法
    证明驱动还在，而 0.9.0 修的正是「残留被误判为已安装 → 永远跳过安装」。
    宁可多重装一次（幂等），也不要让温度永远读不到。
    """
    image_path = _read_image_path()
    if not image_path:
        return False

    path = image_path.strip().strip('"')
    if path.lower().startswith("\\??\\"):
        path = path[4:]
    if path.lower().startswith("\\systemroot\\"):
        path = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), path[12:])
    if os.path.isabs(path):
        # 关键：.sys 真在才算装了（残留键+残留 dll 都不算）
        return os.path.isfile(path)
    # 相对路径（极少见）：无法定位文件，保守按未安装处理，交给安装器兜底
    return False


def service_disabled() -> bool:
    """服务启动类型是否为「禁用」（``Start=4``）。读不到键时返回 ``False``。"""
    key = _open_service_key()
    if key is None:
        return False
    try:
        import winreg

        with key:
            start, _ = winreg.QueryValueEx(key, "Start")
        return int(start) == 4
    except Exception:
        return False


def service_state() -> int | None:
    """SCM 里的服务当前状态（``4`` = 运行中）；查不到返回 ``None``。

    走 ``advapi32`` 的 ``QueryServiceStatus``，**不启动子进程**（不闪黑框、
    不拖慢启动）。非 Windows / 无权限 / 服务不存在时返回 ``None``。
    """
    try:
        import ctypes
        from ctypes import wintypes
    except Exception:  # pragma: no cover - 非 Windows
        return None

    class _ServiceStatus(ctypes.Structure):
        _fields_ = [
            ("dwServiceType", wintypes.DWORD),
            ("dwCurrentState", wintypes.DWORD),
            ("dwControlsAccepted", wintypes.DWORD),
            ("dwWin32ExitCode", wintypes.DWORD),
            ("dwServiceSpecificExitCode", wintypes.DWORD),
            ("dwCheckPoint", wintypes.DWORD),
            ("dwWaitHint", wintypes.DWORD),
        ]

    try:
        advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
        # 必须显式声明 argtypes：句柄是 64 位指针，默认按 32 位 int 传会 OverflowError
        advapi32.OpenSCManagerW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD]
        advapi32.OpenSCManagerW.restype = wintypes.HANDLE
        advapi32.OpenServiceW.argtypes = [wintypes.HANDLE, wintypes.LPCWSTR, wintypes.DWORD]
        advapi32.OpenServiceW.restype = wintypes.HANDLE
        advapi32.QueryServiceStatus.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ServiceStatus)]
        advapi32.QueryServiceStatus.restype = wintypes.BOOL
        advapi32.CloseServiceHandle.argtypes = [wintypes.HANDLE]
        advapi32.CloseServiceHandle.restype = wintypes.BOOL

        scm = advapi32.OpenSCManagerW(None, None, _SC_MANAGER_CONNECT)
        if not scm:
            return None
        try:
            service = advapi32.OpenServiceW(scm, "PawnIO", _SERVICE_QUERY_STATUS)
            if not service:
                return None
            try:
                status = _ServiceStatus()
                if not advapi32.QueryServiceStatus(service, ctypes.byref(status)):
                    return None
                return int(status.dwCurrentState)
            finally:
                advapi32.CloseServiceHandle(service)
        finally:
            advapi32.CloseServiceHandle(scm)
    except Exception:  # pragma: no cover - 环境差异
        return None


def pawnio_running() -> bool:
    """PawnIO 驱动服务**当前是否正在运行**（运行中才真的能读传感器）。

    不再只看 ``Start != 4``：PawnIO 是 ``Start=3`` 按需启动，装好但服务还没被
    加载时旧实现会误报「正在运行」，界面于是把原因说成「温度传感器不可读」。
    """
    if not pawnio_installed():
        return False
    if service_disabled():
        return False
    return service_state() == _SERVICE_RUNNING


def install_state() -> str:
    """``absent`` / ``partial`` / ``installed`` —— 供安装器判断要不要重装。

    ``partial``：注册表键还在，但 DriverStore 里的 .sys 已经没了（卸载残留）。
    这种情况安装器**允许**重新安装（它只在 .sys 存在时报 183）。
    """
    if _open_service_key() is None:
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
    state = service_state()
    return {
        "pawnio_installed": pawnio_installed(),
        "pawnio_running": pawnio_running(),
        "pawnio_service_disabled": service_disabled(),
        "pawnio_service_state": state,
        "dotnet_runtime": os.environ.get("PYTHONNET_RUNTIME", ""),
    }
