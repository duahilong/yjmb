"""统计指定进程（含子进程）的可见控制台窗口数量。

用法: python tools/count_windows.py <pid> [秒数]
在采样期内每 100ms 检查一次所有隐藏/可见窗口，统计属于该进程树的
可见窗口，特别是 ConsoleWindowClass / PseudoConsoleWindow 这类控制台窗口。
"""
import ctypes
import ctypes.wintypes as wt
import subprocess
import sys
import time
from collections import Counter

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def pid_of_window(hwnd):
    pid = wt.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def window_class(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    user32.GetClassNameW(hwnd, buf, 256)
    return buf.value


def process_tree(root_pid):
    """返回 root_pid 及其所有后代进程 pid。"""
    result = {root_pid}
    try:
        out = subprocess.run(
            ["wmic", "process", "get", "ProcessId,ParentProcessId", "/format:csv"],
            capture_output=True, text=True, timeout=10,
            encoding="utf-8", errors="replace",
        ).stdout
    except Exception:
        return result
    children = {}
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) >= 3 and parts[1].isdigit() and parts[2].isdigit():
            children.setdefault(int(parts[2]), []).append(int(parts[1]))
    stack = [root_pid]
    while stack:
        p = stack.pop()
        for c in children.get(p, ()):
            if c not in result:
                result.add(c)
                stack.append(c)
    return result


def scan(pids):
    found = []

    def cb(hwnd, _):
        pid = pid_of_window(hwnd)
        if pid in pids:
            visible = bool(user32.IsWindowVisible(hwnd))
            cls = window_class(hwnd)
            length = user32.GetWindowTextLengthW(hwnd)
            title_buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, title_buf, length + 1)
            found.append((pid, cls, visible, title_buf.value))
        return True

    user32.EnumWindows(WNDENUMPROC(cb), 0)
    return found


def main():
    pid = int(sys.argv[1])
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0
    deadline = time.time() + seconds
    seen = Counter()
    child_pids = set()
    while time.time() < deadline:
        pids = process_tree(pid)
        child_pids |= pids
        for item in scan(pids):
            seen[item] += 1
        time.sleep(0.1)
    print("涉及 pid:", sorted(child_pids))
    console = [k for k in seen if k[1] in ("ConsoleWindowClass", "PseudoConsoleWindow")
               or "console" in k[1].lower() or "conhost" in k[1].lower()]
    print("控制台类窗口:")
    for item, n in sorted(console, key=lambda x: -x[1]):
        pid_, cls, visible, title = item
        print(f"  pid={pid_} class={cls} visible={visible} title={title!r} 采样命中{n}次")
    if not console:
        print("  （无）")
    others = [(k, n) for k, n in seen.items() if k not in console]
    print(f"其他窗口 {len(others)} 个（可见 {sum(1 for k, _ in others if k[2])} 个）")
    for (pid_, cls, visible, title), n in sorted(others, key=lambda kv: -kv[1])[:12]:
        print(f"  pid={pid_} class={cls} visible={visible} title={title[:40]!r}")


if __name__ == "__main__":
    main()
