"""
tests/test_subprocess_safe.py - 子进程「不弹控制台窗口」封装测试

背景：GUI 版 EXE 是 WINDOWS_GUI 子系统，没有控制台；子进程若不带
CREATE_NO_WINDOW 会各自分配一个控制台窗口，表现为黑框一闪。
实测（pythonw 模拟）：不传 flags 出现 5 次可见 PseudoConsoleWindow，
传了就是 0 次。
"""
import pathlib
import re
import subprocess
import sys

import pytest

from utils import subprocess_safe
from utils.subprocess_safe import hidden_startupinfo, no_window_flags, run, run_text


# ---------------------------------------------------------------- 基础行为


@pytest.mark.skipif(sys.platform != "win32", reason="仅 Windows 有控制台窗口概念")
def test_flags_include_create_no_window():
    flags = no_window_flags()
    assert flags & subprocess.CREATE_NO_WINDOW
    assert flags & subprocess.CREATE_NEW_PROCESS_GROUP


@pytest.mark.skipif(sys.platform != "win32", reason="STARTUPINFO 仅 Windows 可用")
def test_startupinfo_hides_window():
    si = hidden_startupinfo()
    assert si is not None
    assert si.dwFlags & subprocess.STARTF_USESHOWWINDOW
    assert si.wShowWindow == subprocess.SW_HIDE


def test_run_text_returns_stripped_output():
    """用系统命令验证封装能拿到文本输出。"""
    if sys.platform == "win32":
        cmd = ["cmd", "/c", "echo", "hello"]
    else:
        cmd = ["echo", "hello"]
    assert run_text(cmd, timeout=10) == "hello"


def test_run_raises_on_nonzero_exit():
    if sys.platform == "win32":
        cmd = ["cmd", "/c", "exit", "3"]
    else:
        cmd = ["false"]
    with pytest.raises(subprocess.CalledProcessError):
        run_text(cmd, timeout=10)


def test_run_reports_returncode_instead_of_raising():
    """run() 不 check，返回码交给调用方，避免异常吞掉诊断信息。"""
    if sys.platform == "win32":
        result = run(["cmd", "/c", "exit", "7"], timeout=10)
    else:
        result = run(["false"], timeout=10)
    assert result.returncode != 0
    assert result.stdout is not None


def test_run_captures_output():
    if sys.platform == "win32":
        result = run(["cmd", "/c", "echo", "captured"], timeout=10)
    else:
        result = run(["echo", "captured"], timeout=10)
    assert "captured" in (result.stdout or "")


def test_run_timeout(monkeypatch):
    """超时必须抛 TimeoutExpired，而不是静默返回空。"""
    monkeypatch.setattr(subprocess_safe.subprocess, "run", _raise_timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        run(["anything"], timeout=0.01)


def _raise_timeout(*args, **kwargs):
    raise subprocess.TimeoutExpired(cmd="x", timeout=kwargs.get("timeout", 0))


# ---------------------------------------------------------------- 强制约束


def test_all_subprocess_calls_go_through_wrapper():
    """回归守卫：项目中不得直接调用 subprocess.run / Popen。

    允许的白名单：
    - utils/subprocess_safe.py（封装本体）
    - tests/（测试自己会造子进程）
    - tools/（诊断脚本，不在产品路径）
    """
    root = pathlib.Path(__file__).resolve().parent.parent
    allowed = {
        root / "utils" / "subprocess_safe.py",
    }
    pattern = re.compile(r"subprocess\.(run|Popen|call|check_output|check_call)\s*\(")
    offenders = []
    for path in root.rglob("*.py"):
        rel = path.relative_to(root)
        if rel.parts[0] in ("tests", "tools", "build", "dist", "prototypes"):
            continue
        # 虚拟环境 / 依赖目录不属于本项目代码（site-packages 里自有 subprocess 调用）
        if any(part in (".venv", "venv", "env", "site-packages", "node_modules")
               for part in rel.parts):
            continue
        if ".trae-html-share-packages" in str(rel):
            continue
        if path in allowed:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for match in pattern.finditer(text):
            line_no = text[: match.start()].count("\n") + 1
            offenders.append(f"{rel}:{line_no} {match.group(0)}")
    assert not offenders, (
        "以下位置直接调用了 subprocess，可能弹控制台窗口，"
        "请改用 utils.subprocess_safe：\n" + "\n".join(offenders)
    )


def test_powershell_module_uses_wrapper():
    """powershell 模块必须复用封装，不能自己再拼一套 creationflags。"""
    from utils import powershell

    source = pathlib.Path(powershell.__file__).read_text(encoding="utf-8")
    assert "_safe_run" in source
    assert "subprocess.run(" not in source
