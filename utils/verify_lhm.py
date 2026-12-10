"""
utils/verify_lhm.py - 打包后 LHM 加载自检

单文件 GUI 版 ``console=False``，没有 stderr 可看。设置环境变量
``HWINFO_VERIFY_LHM=1`` 后，进程只做一次加载自检并退出，结果同时
写到 ``%TEMP%\\hwinfo_lhm_verify.json``（可用 ``HWINFO_VERIFY_OUT`` 覆盖），
这样即使没有控制台也能验证打包产物。

检查链：托管 DLL → coreclr 加载 → Computer.Open → SMBIOS 读取 → 传感器遍历。
"""
from __future__ import annotations

import json
import os
import sys
import tempfile


def _default_out() -> str:
    override = os.environ.get("HWINFO_VERIFY_OUT")
    if override:
        return override
    return os.path.join(tempfile.gettempdir(), "hwinfo_lhm_verify.json")


def run_verify() -> int:
    """执行自检，返回进程退出码（0 成功）。"""
    result = {"ok": False, "frozen": bool(getattr(sys, "frozen", False)), "steps": []}

    def step(name, fn):
        try:
            value = fn()
            result["steps"].append({"step": name, "ok": True, "value": value})
            return value
        except Exception as exc:
            result["steps"].append({"step": name, "ok": False, "error": repr(exc)})
            raise

    try:
        from utils.lhm import loader

        runtime = step(
            "load_runtime",
            lambda: {
                "available": loader.get_runtime().available,
                "dll_dir": loader.get_runtime().dll_dir,
                "error": loader.get_runtime().error,
                "missing_optional": list(loader.get_runtime().missing_optional),
            },
        )
        if not runtime["available"]:
            raise RuntimeError(runtime["error"] or "LHM 运行时不可用")

        from utils.lhm.session import LhmSession

        with LhmSession(enable_sensors=False) as session:
            step(
                "open_session",
                lambda: {
                    "available": session.available,
                    "open_ms": session.open_ms,
                    "is_admin": session.is_admin,
                    "error": session.error,
                },
            )
            if not session.available:
                raise RuntimeError(session.error or "会话未开启")
            smbios = step("read_smbios", session.read_smbios)

        processors = smbios.get("processors") or []
        board = smbios.get("board") or {}
        bios = smbios.get("bios") or {}
        result["values"] = {
            "board_product": board.get("product"),
            "bios_version": bios.get("version"),
            "cpu_version": processors[0].get("version") if processors else None,
            "cpu_socket": processors[0].get("socket") if processors else None,
            "cpu_cores": processors[0].get("core_count") if processors else None,
            "memory_devices": len(smbios.get("memory_devices") or []),
        }

        def _sensors():
            with LhmSession(categories=("cpu", "gpu"), enable_sensors=True) as session:
                snapshot = session.refresh()
                return {
                    "available": session.available,
                    "nodes": len(snapshot.nodes()),
                    "sensors": snapshot.sensor_count(),
                    "valued": snapshot.valued_count(),
                }

        step("sensors_session", _sensors)
        result["ok"] = True
    except Exception as exc:
        result["error"] = repr(exc)

    payload = json.dumps(result, ensure_ascii=False, indent=2)
    out_path = _default_out()
    try:
        with open(out_path, "w", encoding="utf-8") as f:
            f.write(payload)
        result["written_to"] = out_path
    except Exception:
        pass

    try:
        print(payload)
    except Exception:
        pass  # console=False 时没有 stdout

    return 0 if result["ok"] else 1
