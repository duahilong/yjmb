"""
utils/lhm/loader.py - 懒加载 LHM 托管程序集

设计要点（每条都有实测依据，改动前请先看 docs/lhm-integration.md）：

1. **必须走 coreclr**：LHM 0.9.6 的托管依赖面向 .NET 8/9/10，pythonnet 默认的
   .NET Framework 4.x 加载器加载不了。因此在导入 ``clr`` 之前设置
   ``PYTHONNET_RUNTIME=coreclr``。
2. **所有 DLL 必须平铺在同一目录**：按 TFM 分子目录会解析不到依赖。
3. **失败一律不抛异常**，返回带 ``error`` 的 ``LhmRuntime``，由上层决定降级。
4. 加载过程全局只做一次；失败也缓存，避免每次采集都重试昂贵的失败路径。
"""
from __future__ import annotations

import os
import sys
import threading

_LOCK = threading.Lock()
_RUNTIME: "LhmRuntime | None" = None

# 缺任何一个都会在加载或 Computer.Open() 阶段直接失败。实测缺
# BlackSharp.Core 时 Open() 在 StorageGroup 构造里抛 FileNotFoundException。
_REQUIRED_DLLS = (
    "LibreHardwareMonitorLib.dll",
    "BlackSharp.Core.dll",
    "DiskInfoToolkit.dll",
    "HidSharp.dll",
    "RAMSPDToolkit-NDD.dll",
)

# 这些程序集在 .NET 10 运行时里可能已由共享框架提供，缺失只影响部分功能
# （例如 System.Management 相关传感器），不阻止加载。
_OPTIONAL_DLLS = (
    "System.Management.dll",
    "System.IO.Ports.dll",
    "System.Threading.AccessControl.dll",
    "System.Memory.dll",
)


class LhmRuntime:
    """加载结果。``available`` 为 False 时其余字段无意义。"""

    __slots__ = (
        "available", "error", "dll_dir", "clr", "Computer", "IVisitor",
        "missing_optional",
    )

    def __init__(
        self,
        available: bool,
        error: str = "",
        dll_dir: str = "",
        clr=None,
        Computer=None,
        IVisitor=None,
        missing_optional=None,
    ):
        self.available = available
        self.error = error
        self.dll_dir = dll_dir
        self.clr = clr
        self.Computer = Computer
        self.IVisitor = IVisitor
        self.missing_optional = list(missing_optional or ())

    def __repr__(self) -> str:
        if self.available:
            return f"<LhmRuntime ok dir={self.dll_dir}>"
        return f"<LhmRuntime unavailable: {self.error}>"


def default_dll_dir() -> str:
    """托管 DLL 目录：源码取 utils/lhm/runtimes，打包取 _MEIPASS 下同名目录。

    也支持环境变量 ``HWINFO_LHM_DIR`` 覆盖，便于本地用别的 LHM 版本做对照。
    """
    override = os.environ.get("HWINFO_LHM_DIR")
    if override:
        return override
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        return os.path.join(meipass, "utils", "lhm", "runtimes")
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), "runtimes")


def _missing_dlls(dll_dir: str) -> list[str]:
    if not os.path.isdir(dll_dir):
        return list(_REQUIRED_DLLS)
    return [n for n in _REQUIRED_DLLS if not os.path.isfile(os.path.join(dll_dir, n))]


def _patch_clr_loader_dotnet_probe() -> None:
    """堵掉 clr_loader 探测 .NET 运行时时的黑框。

    ``clr_loader.util.find.find_runtimes_using_cli`` 用 ``subprocess.check_output``
    直接执行 ``dotnet --list-runtimes``，既没有 ``CREATE_NO_WINDOW`` 也没有隐藏
    ``startupinfo``。在无控制台的 GUI 进程里，这会弹出一个真正的控制台窗口
    （实测单次调用出现 2 个可见窗口：``CASCADIA_HOSTING_WINDOW_CLASS`` +
    ``PseudoConsoleWindow``），表现为启动时黑框一闪。

    这里把该函数替换成走 ``utils.subprocess_safe`` 的版本，输出解析逻辑保持
    与原实现一致。上游改版时即使属性不存在也只是跳过，不影响 LHM 可用性。
    """
    try:
        from clr_loader.util import find as clr_find
    except Exception:
        return  # 没有 clr_loader（例如未安装 pythonnet），无需处理

    if getattr(clr_find, "_hwinfo_no_window_patched", False):
        return

    try:
        from pathlib import Path
        import re

        from utils import subprocess_safe

        def patched(dotnet_cli):
            # 调用时再取 run：便于测试替换，也避免把实现过早绑死
            result = subprocess_safe.run(
                [str(dotnet_cli), "--list-runtimes"], timeout=30, encoding="UTF-8"
            )
            runtime_re = re.compile(r"(?P<name>\S+) (?P<version>\S+) \[(?P<path>[^\]]+)\]")
            specs = []
            for line in (result.stdout or "").splitlines():
                m = runtime_re.match(line)
                if not m:
                    continue
                path = Path(m.group("path"))
                version = m.group("version")
                if path.is_dir():
                    specs.append(clr_find.DotnetCoreRuntimeSpec(
                        m.group("name"), version, path / version))
            return iter(specs)

        clr_find.find_runtimes_using_cli = patched
        clr_find._hwinfo_no_window_patched = True
    except Exception:
        # 上游结构变化时静默放弃：功能不受影响，最多还是可能闪一下
        return


def _load(dll_dir: str) -> LhmRuntime:
    missing = _missing_dlls(dll_dir)
    if missing:
        return LhmRuntime(
            False,
            f"缺少托管 DLL {len(missing)} 个（目录 {dll_dir}）：{', '.join(missing)}",
            dll_dir,
        )

    if sys.platform != "win32":
        return LhmRuntime(False, "LibreHardwareMonitorLib 仅支持 Windows", dll_dir)

    if os.environ.get("PYTHONNET_RUNTIME") != "coreclr":
        os.environ["PYTHONNET_RUNTIME"] = "coreclr"

    # 必须在 import clr 之前完成：pythonnet 初始化 coreclr 时会调用
    # clr_loader 探测已安装的 .NET 运行时。
    _patch_clr_loader_dotnet_probe()

    if hasattr(os, "add_dll_directory"):
        os.add_dll_directory(dll_dir)
    if dll_dir not in sys.path:
        sys.path.append(dll_dir)

    try:
        import clr  # noqa: F401  pythonnet
    except Exception as exc:  # pragma: no cover - 取决于运行环境
        return LhmRuntime(False, f"pythonnet 不可用: {exc}", dll_dir)

    try:
        clr.AddReference("LibreHardwareMonitorLib")
        from LibreHardwareMonitor.Hardware import Computer, IVisitor
    except Exception as exc:  # pragma: no cover - 取决于运行环境
        return LhmRuntime(False, f"加载 LibreHardwareMonitorLib 失败: {exc}", dll_dir)

    missing_optional = [
        n for n in _OPTIONAL_DLLS if not os.path.isfile(os.path.join(dll_dir, n))
    ]
    return LhmRuntime(
        True, "", dll_dir, clr, Computer, IVisitor, missing_optional
    )


def get_runtime(dll_dir: str | None = None) -> LhmRuntime:
    """返回全局唯一的加载结果（线程安全，失败也会缓存）。"""
    global _RUNTIME
    if _RUNTIME is not None:
        return _RUNTIME
    with _LOCK:
        if _RUNTIME is None:
            _RUNTIME = _load(dll_dir or default_dll_dir())
        return _RUNTIME


def reset_runtime() -> None:
    """清空缓存（测试用；生产代码不需要调用）。"""
    global _RUNTIME
    with _LOCK:
        _RUNTIME = None


def is_available() -> bool:
    """LHM 托管库是否可用"""
    return get_runtime().available


def runtime_error() -> str:
    """不可用原因；可用时为空字符串。"""
    return get_runtime().error
