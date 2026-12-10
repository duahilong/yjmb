"""
utils/startup_trace.py - 启动轨迹与「黑框」诊断

用途：排查「双击 EXE 时闪一下黑色命令行窗口」这类只在特定权限下复现的问题。
它做三件事：

1. **阶段打点**：记录启动各阶段的时间戳，确定黑框出现在哪一步。
2. **子进程审计**：接管 ``subprocess.Popen``，记录每一个被创建的子进程及其
   参数与 ``creationflags``，能直接看出是不是某个子进程没带 ``CREATE_NO_WINDOW``。
3. **窗口监控**：后台线程轮询本进程树相关的控制台类窗口
   （``ConsoleWindowClass`` / ``PseudoConsoleWindow``），一旦出现即记录
   最可疑的进程候选（采样瞬间新出现的进程、命令行、父进程），因为窗口
   往往存在几十毫秒就消失，事后无法追溯。

默认**关闭**，避免给正常启动增加负担。启用方式（任一）：

- 环境变量 ``HWINFO_STARTUP_TRACE=1``
- EXE 同目录（或项目根目录）存在 ``debug.cfg``，内容含 ``startup_trace=1``

日志位置：

- ``%TEMP%\\hwinfo_startup_<时间戳>.log``
- 若存在 ``config.yaml`` 的 ``debug.log_dir``，则写到该目录

注意：监控线程每 25ms 轮询一次窗口与进程，CPU 开销可忽略（<0.5%），
但会让启动变慢几十毫秒，因此只在排障时开启。
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from datetime import datetime

_TRACING = False
_LOG = None
_LOCK = threading.Lock()
_START = time.perf_counter()
_ORIG_POPEN = None
_WATCHER = None
_STOP = threading.Event()

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
CONSOLE_CLASSES = {"ConsoleWindowClass", "PseudoConsoleWindow", "CASCADIA_HOSTING_WINDOW_CLASS"}


# ---------------------------------------------------------------- 开关


def _config_flag() -> bool:
    """读取 debug.cfg 中的 startup_trace 开关。"""
    roots = []
    if getattr(sys, "frozen", False):
        roots.append(os.path.dirname(sys.executable))
    roots.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    for root in roots:
        path = os.path.join(root, "debug.cfg")
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("#") or "=" not in line:
                        continue
                    key, _, value = line.partition("=")
                    if key.strip().lower() == "startup_trace":
                        return value.strip().lower() in ("1", "true", "yes", "on")
        except OSError:
            continue
    return False


def enabled() -> bool:
    """是否启用启动诊断。"""
    if os.environ.get("HWINFO_STARTUP_TRACE", "") in ("1", "true", "yes", "on"):
        return True
    return _config_flag()


def _log_path() -> str:
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    base = tempfile.gettempdir()
    try:
        from config.settings import Settings

        custom = Settings()._config.get("debug", {}).get("log_dir")
        if custom and os.path.isdir(custom):
            base = custom
    except Exception:
        pass
    return os.path.join(base, f"hwinfo_startup_{stamp}.log")


# ---------------------------------------------------------------- 打点


def mark(stage: str, detail: str = "") -> None:
    """记录一个阶段打点。未启用时是空操作（几乎零开销）。"""
    if not _TRACING or _LOG is None:
        return
    elapsed = (time.perf_counter() - _START) * 1000
    line = f"[{elapsed:9.2f}ms] {stage}"
    if detail:
        line += f" | {detail}"
    with _LOCK:
        try:
            _LOG.write(line + "\n")
            _LOG.flush()
        except Exception:
            pass


def event(name: str, detail: str = "") -> None:
    """记录一次诊断事件（窗口出现、子进程创建等）。"""
    mark(f"EVENT:{name}", detail)


# ---------------------------------------------------------------- 子进程审计


def _install_popen_hook() -> None:
    """包装 subprocess.Popen，记录所有子进程的创建。"""
    global _ORIG_POPEN
    if _ORIG_POPEN is not None:
        return
    _ORIG_POPEN = subprocess.Popen

    orig = _ORIG_POPEN

    class TracingPopen(orig):
        def __init__(self, *args, **kwargs):
            try:
                cmd = args[0] if args else kwargs.get("args")
                flags = kwargs.get("creationflags", 0)
                si = kwargs.get("startupinfo")
                hidden = bool(si is not None and getattr(si, "dwFlags", 0) & 0x1)
                text = cmd if isinstance(cmd, str) else " ".join(str(c) for c in (cmd or []))
                create_no_window = bool(flags & getattr(subprocess, "CREATE_NO_WINDOW", 0))
                mark(
                    "SUBPROCESS",
                    f"cmd={text[:160]!r} flags=0x{flags:08X} "
                    f"CREATE_NO_WINDOW={create_no_window} startupinfo_hidden={hidden}",
                )
                if not create_no_window:
                    mark("SUBPROCESS_WARNING", "该子进程未带 CREATE_NO_WINDOW，可能弹控制台窗口")
            except Exception:
                pass
            super().__init__(*args, **kwargs)

    subprocess.Popen = TracingPopen
    # subprocess.run 内部通过模块全局 Popen 调用，替换后自动生效
    mark("HOOK", "已接管 subprocess.Popen")


def _uninstall_popen_hook() -> None:
    global _ORIG_POPEN
    if _ORIG_POPEN is not None:
        subprocess.Popen = _ORIG_POPEN
        _ORIG_POPEN = None


# ---------------------------------------------------------------- 窗口监控


def _visible_console_windows():
    """当前所有可见的控制台类窗口 [(hwnd, pid, class)]"""
    found = []
    user32 = ctypes.windll.user32

    def cb(hwnd, _):
        try:
            buf = ctypes.create_unicode_buffer(256)
            user32.GetClassNameW(hwnd, buf, 256)
            if buf.value in CONSOLE_CLASSES and user32.IsWindowVisible(hwnd):
                pid = wt.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                found.append((hwnd, pid.value, buf.value))
        except Exception:
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def _snapshot_processes() -> dict:
    """{pid: (name, ppid, cmdline)}，用 tasklist 轻量枚举。"""
    procs = {}
    try:
        import csv
        import io

        from utils.subprocess_safe import run as _safe_run

        out = _safe_run(
            ["tasklist", "/fo", "csv", "/nh"],
            timeout=5,
            encoding="mbcs",
        ).stdout
        for row in csv.reader(io.StringIO(out)):
            if len(row) >= 2 and row[1].isdigit():
                procs[int(row[1])] = (row[0], None, "")
    except Exception:
        pass
    return procs


def _proc_command_line(pid: int) -> str:
    """尽力取命令行：优先 wmic，失败回退空串（保持低开销）。"""
    try:
        from utils.subprocess_safe import run as _safe_run

        out = _safe_run(
            ["wmic", "process", "where", f"ProcessId={pid}", "get",
             "CommandLine,ParentProcessId", "/format:list"],
            timeout=3,
            encoding="mbcs",
        ).stdout
        return " ".join(line.strip() for line in out.splitlines() if line.strip())
    except Exception:
        return ""


def _watcher_loop(interval: float = 0.025, duration: float = 30.0) -> None:
    """轮询可见控制台窗口，出现即记录上下文。"""
    seen_hwnds = set()
    baseline = set(_snapshot_processes())
    last_snapshot = baseline
    deadline = time.perf_counter() + duration
    mark("WATCHER", f"开始监控控制台窗口（{interval*1000:.0f}ms 采样，{duration:.0f}s）")

    while not _STOP.is_set() and time.perf_counter() < deadline:
        try:
            for hwnd, pid, cls in _visible_console_windows():
                if hwnd in seen_hwnds:
                    continue
                seen_hwnds.add(hwnd)

                current = set(_snapshot_processes())
                new_pids = current - last_snapshot
                last_snapshot = current

                details = [f"hwnd=0x{hwnd:X} pid={pid} class={cls}"]
                if new_pids:
                    details.append(f"采样期间新进程 pid={sorted(new_pids)}")
                cmd = _proc_command_line(pid)
                if cmd:
                    details.append(f"该窗口 owner 命令行={cmd[:200]}")
                else:
                    details.append("窗口 owner 可能是 conhost（取不到命令行）")

                mark("CONSOLE_WINDOW_DETECTED", " ; ".join(details))
                if new_pids:
                    for np in sorted(new_pids):
                        name = _snapshot_processes().get(np, ("?",))[0]
                        mark("NEW_PROCESS", f"pid={np} name={name} cmd={_proc_command_line(np)[:200]}")
            time.sleep(interval)
        except Exception:
            time.sleep(interval)

    mark("WATCHER", f"监控结束，共发现 {len(seen_hwnds)} 个控制台窗口")


# ---------------------------------------------------------------- 生命周期


def start(extra: dict | None = None) -> bool:
    """开启启动诊断。返回是否真的开启。"""
    global _TRACING, _LOG, _START, _WATCHER
    if not enabled() or _TRACING:
        return _TRACING
    _START = time.perf_counter()
    try:
        path = _log_path()
        _LOG = open(path, "w", encoding="utf-8", buffering=1)
    except Exception:
        return False
    _TRACING = True
    _STOP.clear()

    mark("START", f"exe={sys.executable} frozen={getattr(sys, 'frozen', False)} pid={os.getpid()}")
    try:
        is_admin = bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        is_admin = None
    mark("ENV", f"admin={is_admin} argv={sys.argv[1:]!r} cwd={os.getcwd()}")
    for key, value in (extra or {}).items():
        mark("ENV", f"{key}={value}")

    _install_popen_hook()
    _WATCHER = threading.Thread(target=_watcher_loop, name="hwinfo-console-watch", daemon=True)
    _WATCHER.start()
    return True


def stop(detail: str = "") -> None:
    """关闭诊断，写出汇总。"""
    global _TRACING, _LOG
    if not _TRACING:
        return
    mark("STOP", detail)
    _STOP.set()
    try:
        _uninstall_popen_hook()
    except Exception:
        pass
    with _LOCK:
        try:
            if _LOG:
                _LOG.flush()
                _LOG.close()
        except Exception:
            pass
        _LOG = None
    _TRACING = False


def log_path() -> str | None:
    """当前日志路径（未开启时为 None）。"""
    with _LOCK:
        return getattr(_LOG, "name", None) if _LOG else None


def install_excepthook() -> None:
    """把未捕获异常也写进启动日志，便于排查首帧崩溃。"""
    if not _TRACING:
        return
    original = sys.excepthook

    def hook(exc_type, exc, tb):
        mark("UNCAUGHT", "".join(traceback.format_exception(exc_type, exc, tb))[:2000])
        original(exc_type, exc, tb)

    sys.excepthook = hook
