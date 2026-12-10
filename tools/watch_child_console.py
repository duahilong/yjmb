"""找出 GUI 运行期间由程序触发的、会产生控制台窗口的子进程。

用法: pythonw tools/watch_child_console.py <秒数> <result_json> [exe路径]

启动指定 EXE（默认 dist/HWInfo.exe），在采样期内每 20ms 枚举窗口，
同时记录 EXE 进程树与系统里新出现的 conhost.exe。
"""
import ctypes
import ctypes.wintypes as wt
import json
import subprocess
import sys
import time

user32 = ctypes.windll.user32
WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def console_windows():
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
            found.append({"pid": pid.value, "class": cls, "title": title.value})
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def procs(names):
    try:
        out = subprocess.run(
            ["tasklist", "/fo", "csv", "/nh"],
            capture_output=True, text=True, timeout=5,
            encoding="mbcs", errors="replace",
        ).stdout
    except Exception:
        return {}
    result = {}
    for line in out.splitlines():
        parts = [p.strip('"') for p in line.split('","')]
        if len(parts) >= 2 and parts[0].lower() in names:
            result.setdefault(parts[0].lower(), 0)
            result[parts[0].lower()] += 1
    return result


def main():
    seconds = float(sys.argv[1])
    out_path = sys.argv[2]
    exe = sys.argv[3] if len(sys.argv) > 3 else r"D:\Code-Project\jkmb\dist\HWInfo.exe"

    EXE_NAMES = {"hw.info".replace("hw.", "hw"), "netsh.exe", "powershell.exe",
                 "conhost.exe", "wmic.exe", "cmd.exe"}

    before = procs(EXE_NAMES)
    proc = subprocess.Popen([exe])
    hits = []
    deadline = time.time() + seconds
    seen = set()
    while time.time() < deadline:
        for w in console_windows():
            key = (w["pid"], w["class"], w["title"])
            if key not in seen:
                seen.add(key)
                hits.append(w)
        time.sleep(0.02)
    after = procs(EXE_NAMES)
    try:
        proc.kill()
    except Exception:
        pass

    payload = {
        "exe": exe,
        "seconds": seconds,
        "process_delta": {
            k: after.get(k, 0) - before.get(k, 0) for k in set(before) | set(after)
        },
        "console_hits": hits,
        "hit_count": len(hits),
    }
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    main()