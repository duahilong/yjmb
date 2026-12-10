"""受控实验：从「无控制台的窗口程序」里调用 netsh，观察是否闪出控制台窗口。

用法：
    pythonw tools/probe_netsh_console.py <mode> <result_json>

mode:
    no_window  -> subprocess.run(..., creationflags=CREATE_NO_WINDOW)   项目当前做法
    default    -> 不传 creationflags（对照组）
    wmic       -> 同样跑一次 wmic（排除是不是只有 netsh 有问题）

必须用 pythonw.exe 启动，模拟 EXE 的 console=False 环境。
"""
import ctypes
import ctypes.wintypes as wt
import json
import subprocess
import sys
import threading
import time

user32 = ctypes.windll.user32
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def console_windows():
    """当前所有可见的控制台窗口 [(pid, class, title)]"""
    found = []

    def cb(hwnd, _):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, buf, 256)
        cls = buf.value
        if cls in ("ConsoleWindowClass", "PseudoConsoleWindow") and user32.IsWindowVisible(hwnd):
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            n = user32.GetWindowTextLengthW(hwnd)
            title = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(hwnd, title, n + 1)
            found.append((pid.value, cls, title.value))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def watcher(stop, hits):
    while not stop.is_set():
        for w in console_windows():
            hits.append(w)
        time.sleep(0.01)


def main():
    mode = sys.argv[1]
    out_path = sys.argv[2]

    hits = []
    stop = threading.Event()
    t = threading.Thread(target=watcher, args=(stop, hits), daemon=True)
    t.start()

    cmd = ["netsh", "wlan", "show", "interfaces"]
    own_console = bool(ctypes.windll.kernel32.GetConsoleWindow())

    started = time.perf_counter()
    try:
        if mode == "no_window":
            subprocess.run(cmd, capture_output=True, timeout=5,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        elif mode == "default":
            subprocess.run(cmd, capture_output=True, timeout=5)
        elif mode == "wrapper":
            import os
            sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
            from utils.powershell import run_command
            run_command(cmd, timeout=5)
        elif mode == "wmic":
            subprocess.run(["wmic", "cpu", "get", "name"], capture_output=True,
                           timeout=5, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        else:
            raise SystemExit(f"unknown mode {mode}")
    except Exception as exc:
        hits.append((-1, "EXCEPTION", repr(exc)))
    elapsed = time.perf_counter() - started

    time.sleep(0.3)
    stop.set()
    t.join(timeout=2)

    payload = {
        "mode": mode,
        "elapsed_s": round(elapsed, 3),
        "own_process_has_console": own_console,
        "console_window_hits": hits,
        "hit_count": len(hits),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()