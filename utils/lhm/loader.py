"""
utils/lhm/loader.py - 懒加载 LHM 托管程序集

设计要点（每条都有实测依据，改动前请先看 docs/lhm-integration.md）：

1. **必须走 coreclr**：LHM 0.9.6 的托管依赖面向 .NET 8/9/10，pythonnet 默认的
   .NET Framework 4.x 加载器加载不了。具体用哪个 coreclr 版本由
   ``_configure_runtime()`` 按 LHM DLL 的 TFM 选，见那里的注释（选错版本是
   其他机器上 “Failed to create a .NET runtime (coreclr)” 的根因）。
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

# LHM 0.9.6 的托管 DLL 编译目标 TFM（来源：NuGet 包 runtimes/win-x64/lib/netX），
# 按优先履排列：运行时主版本必须与 DLL 的 TFM 对得上，否则会缺 API
# （例如用 net8 去跑 net10 的 DLL 会报 “Could not load type MemoryMarshal”）。
_TFM_PREFERENCE = {"net10.0": 10, "net9.0": 9, "net8.0": 8}

# 缺任何一个都会在加载或 Computer.Open() 阶段直接失败。实测缺
# BlackSharp.Core 时 Open() 在 StorageGroup 构造里抛 FileNotFoundException。
# 全部为 **net472** 资产（见 runtimes/README.md）：.NET Framework 4.8 是
# Windows 10/11 的系统组件，用户机器不需要安装任何东西。
_REQUIRED_DLLS = (
    "LibreHardwareMonitorLib.dll",
    "BlackSharp.Core.dll",
    "DiskInfoToolkit.dll",
    "HidSharp.dll",
    "RAMSPDToolkit-NDD.dll",
)

# 这些 Base Class Library 程序集版本老于 .NET Framework 4.8 自带的对应版本，
# 默认会被系统程序集覆盖；net472 资产实测不需要它们也能跑。
# 缺失只影响极端环境（如被裁剪的 .NET 4.x），不阻止加载。
_OPTIONAL_DLLS = (
    "System.Management.dll",
    "System.IO.Ports.dll",
    "System.Threading.AccessControl.dll",
    "System.IO.FileSystem.AccessControl.dll",
    "System.Memory.dll",
    "System.Runtime.CompilerServices.Unsafe.dll",
    "System.Numerics.Vectors.dll",
    "Microsoft.Win32.Registry.dll",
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

        # 顺带堵一个同类坑：共享目录里混入人为改名/残缺目录（备份 `_10.0.16_off`
        # 之类）时，``version_info`` 解析会抛 ValueError，把整条 LHM 加载链
        # 直接带死（pythonnet 内部也调这个函数）。这里只过滤掉解析不了的那几个，
        # 正常运行时一个都不会少。
        original_find_runtimes = clr_find.find_runtimes

        def safe_find_runtimes():
            for spec in original_find_runtimes():
                try:
                    spec.version_info  # noqa: B018  触发解析校验
                except Exception:
                    continue
                yield spec

        clr_find.find_runtimes = safe_find_runtimes
        # clr_loader 包本身在导入时把 find_runtimes 绑进了自己的命名空间，
        # 只改 clr_loader.util.find 里的名字不够（两处都要替换）。
        try:
            import clr_loader

            clr_loader.find_runtimes = safe_find_runtimes
        except Exception:
            pass
    except Exception:
        # 上游结构变化时静默放弃：功能不受影响，最多还是可能闪一下
        return


def bundled_dotnet_root() -> str:
    """随 EXE 分发的 .NET 运行时目录；设有返回空串。

    目录结构必须是 hostfxr 认的那种（由 ``tools/make_dotnet_bundle.py`` 生成）：

        dotnet/host/fxr/<ver>/hostfxr.dll
        dotnet/shared/Microsoft.NETCore.App/<ver>/*.dll

    **这是“用户机器不装 .NET 也能跑”的关键**：只要这个目录在，
    就不依赖系统安装的运行时（也不依赖 ``dotnet`` CLI）。
    """
    override = os.environ.get("HWINFO_DOTNET_ROOT")
    candidates = []
    if override:
        candidates.append(override)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidates.append(os.path.join(meipass, "dotnet"))
    here = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    candidates.append(os.path.join(here, "build", "dotnet-bundle"))
    candidates.append(os.path.join(here, "dotnet"))

    for path in candidates:
        if path and os.path.isdir(os.path.join(path, "host", "fxr")):
            return os.path.abspath(path)
    return ""


def _bundled_runtime_specs(root: str) -> list:
    """枚举自带运行时下的 Microsoft.NETCore.App 版本（不调 dotnet CLI）。"""
    base = os.path.join(root, "shared", "Microsoft.NETCore.App")
    if not os.path.isdir(base):
        return []
    try:
        from clr_loader.util.runtime_spec import DotnetCoreRuntimeSpec
    except Exception:
        return []
    specs = []
    for name in sorted(os.listdir(base)):
        path = os.path.join(base, name)
        if not os.path.isdir(path):
            continue
        spec = DotnetCoreRuntimeSpec("Microsoft.NETCore.App", name, path)
        try:
            spec.version_info  # noqa: B018  过滤坏目录
        except Exception:
            continue
        specs.append(spec)
    return specs


def _configure_runtime() -> bool:
    """在 ``import clr`` 之前决定 pythonnet 用哪个 .NET 运行时。

    现在的默认选择是 **.NET Framework 4.x（netfx）**：

    - .NET Framework 4.8 是 Windows 10 / 11 的**系统组件**，装机自带，
      所以用户机器**不需要安装任何东西**，EXE 也不用内嵌 93MB 运行时；
    - 对应的托管 DLL 是 LHM 0.9.6 的 **net472 资产**（``runtimes/`` 目录）；
    - pythonnet 的 netfx 加载器几乎零成本（实测 load 0.43s / Open 0.48s），
      比 coreclr 快，也不会有 hostfxr 找不到运行时的整条失败链路。

    只有显式指定 ``HWINFO_DOTNET_RUNTIME=coreclr`` 时，才回退到 coreclr 路径：
    自带运行时（``build/dotnet-bundle``，供不想依赖 .NET Framework 的场景）
    → 系统已装运行时，并按 LHM DLL 的 TFM 选**最低的匹配主版本**。
    那个分支里不要只设 ``PYTHONNET_RUNTIME=coreclr``：pythonnet 会取“版本最高的
    运行时”，开发机装 10、用户机只有 8 时就报
    ``Failed to create a .NET runtime (coreclr)``。

    任何一步失败都静默回退，不影响启动。
    """
    if sys.platform != "win32":
        return False

    try:
        import pythonnet

        if getattr(pythonnet, "_LOADED", False):
            return False  # 已经初始化过，无法再改
    except Exception:
        return False

    wanted = (os.environ.get("HWINFO_DOTNET_RUNTIME") or "").strip().lower()
    if wanted in ("", "netfx", "framework"):
        if _has_netfx():
            os.environ["PYTHONNET_RUNTIME"] = "netfx"
            os.environ.pop("PYTHONNET_CORECLR_RUNTIME_VERSION", None)
            return True
        # 没有 .NET Framework（极少见）就落到 coreclr 分支继续尝试
        wanted = "coreclr"

    root = bundled_dotnet_root()
    if root:
        chosen = _prefer_lowest(_bundled_runtime_specs(root))
        # DOTNET_ROOT：clr_loader 找 hostfxr 时优先看这个环境变量；
        # PYTHONNET_CORECLR_DOTNET_ROOT：作为参数传给 get_coreclr(dotnet_root=...)
        os.environ["DOTNET_ROOT"] = root
        os.environ["PYTHONNET_CORECLR_DOTNET_ROOT"] = root
    else:
        chosen = _prefer_lowest(_system_runtime_specs())

    if chosen is None:
        return False

    os.environ["PYTHONNET_CORECLR_RUNTIME_VERSION"] = f"{chosen.version_info[0]}.{chosen.version_info[1]}"
    os.environ["PYTHONNET_RUNTIME"] = "coreclr"
    return True


def _setup_bundled_coreclr() -> bool:
    """若带齐了 **net10.0 资产 + .NET 10 运行时**，就用 coreclr 加载。

    **不能和 net472 资产混用**：net472 的 LHM 依赖
    ``System.Threading.Mutex(Boolean, String, Boolean ByRef, MutexSecurity)``，
    这个重载在 .NET Core / 5+ 里已被移除，coreclr 下 ``Computer.Open()`` 会报
    ``Method not found: Mutex..ctor(...)``（实测）。

    因此只有把 ``utils/lhm/runtimes`` 换成 net10.0 资产时才该走这里；
    默认发行包是 net472 + .NET Framework，不会走到。
    """
    root = bundled_dotnet_root()
    if not root:
        return False
    chosen = _prefer_lowest(_bundled_runtime_specs(root))
    if chosen is None:
        return False
    os.environ["DOTNET_ROOT"] = root
    os.environ["PYTHONNET_CORECLR_DOTNET_ROOT"] = root
    os.environ["PYTHONNET_CORECLR_RUNTIME_VERSION"] = (
        f"{chosen.version_info[0]}.{chosen.version_info[1]}"
    )
    os.environ["PYTHONNET_RUNTIME"] = "coreclr"
    return True


def _has_netfx() -> bool:
    """系统是否装了 .NET Framework 4.6+（Win10/11 自带 4.8，一般总是 True）。"""
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\NET Framework Setup\NDP\v4\Full",
        ) as key:
            release, _ = winreg.QueryValueEx(key, "Release")
        return int(release) >= 393295  # 4.6
    except Exception:
        return False


def _system_runtime_specs() -> list:
    """枚举系统已装 .NET 运行时（``dotnet --list-runtimes`` 或 shared 目录）。"""
    try:
        from clr_loader.util import find as clr_find

        specs = list(clr_find.find_runtimes())
    except Exception:
        specs = []
    valid = []
    for spec in specs:
        try:
            spec.version_info  # noqa: B018  触发解析校验（坏目录直接跳过）
        except Exception:
            continue
        valid.append(spec)
    return valid


def _prefer_lowest(specs: list):
    """按 LHM DLL 的 TFM 取**最低**的匹配版本；没有匹配 TFM 时取最低版本。

    选版本：优先满足 LHM DLL 的 TFM 主版本（net10 → net9 → net8），取其中
    **最低**的那个（运行时低→高向上兼容）；连匹配的 TFM 都没有就取最低版本。
    绝不取“最高版本”—— 那正是换机器就报 “Failed to create a .NET runtime” 的原因。
    """
    cores = [s for s in specs if getattr(s, "name", "") == "Microsoft.NETCore.App"]
    if not cores:
        return None

    for name in _TFM_PREFERENCE:
        major = _TFM_PREFERENCE[name]
        matches = [s for s in cores if s.version_info[0] == major]
        if matches:
            return min(matches, key=lambda s: s.version_info)
    return min(cores, key=lambda s: s.version_info)


def _choose_runtime_spec():
    """选一个可用的 .NET 运行时：优先随 EXE 自带的，其次系统已装。"""
    root = bundled_dotnet_root()
    if root:
        chosen = _prefer_lowest(_bundled_runtime_specs(root))
        if chosen is not None:
            return chosen
    return _prefer_lowest(_system_runtime_specs())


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

    # 先装 clr_loader 的补丁（去黑框 + 过滤坏目录），两种分支都需要
    _patch_clr_loader_dotnet_probe()

    if not _configure_runtime():
        # 回退：旧行为（让 pythonnet 自己按最高版本选 coreclr）
        if os.environ.get("PYTHONNET_RUNTIME") != "coreclr":
            os.environ["PYTHONNET_RUNTIME"] = "coreclr"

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
