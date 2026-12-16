# -*- mode: python ; coding: utf-8 -*-
"""
build/win_version.py - 生成 EXE 的 Windows 版本资源（VSVersionInfo）

**为什么单独一个模块**：GUI（`hwinfo.spec`）与 CLI（`hwinfo-cli.spec`）两个 spec
要写同一份版本信息，而版本号必须和 `pyproject.toml` 保持一致 —— 以前 EXE 属性里
版本信息是空的（两个 spec 都没有 `version=`），程序内部又另有一份硬编码回退值。

PyInstaller 的 ``EXE(version=...)`` 接受两种值：

- ``versioninfo.VSVersionInfo`` 对象（本模块返回的，直接用，不需要中间文件）；
- 一个版本信息文本文件的路径（``load_version_info_from_text_file``）。

**不填的字段**：``CompanyName`` / ``LegalCopyright`` 没有可信来源，
空着比编造一个署名好。需要的话在 :data:`EXTRA_STRINGS` 里补。
"""
from __future__ import annotations

import os
import re

#: 简体中文 + Unicode 代码页（描述是中文）
_LANG_CODEPAGE = "080404B0"
_TRANSLATION = [0x0804, 1200]

_PRODUCT_NAME = "HWInfo"
_FILE_DESCRIPTION = "HWInfo — Windows 硬件检测工具"

#: 需要时在这里补字段，例如 {"CompanyName": "xxx", "LegalCopyright": "Copyright (c) ..."}
EXTRA_STRINGS: dict[str, str] = {}


def read_project_version(root: str) -> str:
    """从 ``pyproject.toml`` 读 ``[project].version``。

    读不到就抛错 —— 版本号必须来自唯一来源，不猜、不用默认值。
    """
    path = os.path.join(root, "pyproject.toml")
    try:
        import tomllib

        with open(path, "rb") as handle:
            data = tomllib.load(handle)
        version = str((data.get("project") or {}).get("version") or "").strip()
        if version:
            return version
    except Exception:  # pragma: no cover - 老 Python 没有 tomllib 时走下面的正则
        pass

    with open(path, "r", encoding="utf-8") as handle:
        text = handle.read()
    match = re.search(r'^\s*version\s*=\s*["\']([^"\']+)["\']', text, re.MULTILINE)
    if not match:
        raise RuntimeError(f"在 {path} 里找不到 project.version，无法生成版本资源")
    return match.group(1).strip()


def _four_part(version: str) -> tuple[int, int, int, int]:
    """``0.9.3`` → ``(0, 9, 3, 0)``；非数字段按 0 处理。"""
    parts: list[int] = []
    for chunk in version.split(".")[:4]:
        digits = re.match(r"(\d+)", chunk)
        parts.append(int(digits.group(1)) if digits else 0)
    while len(parts) < 4:
        parts.append(0)
    return parts[0], parts[1], parts[2], parts[3]


def build_version_info(root: str, original_filename: str, internal_name: str):
    """返回 PyInstaller 可直接用的 ``VSVersionInfo`` 对象。"""
    from PyInstaller.utils.win32 import versioninfo as vi

    version = read_project_version(root)
    quad = _four_part(version)

    strings = [
        vi.StringStruct("FileDescription", _FILE_DESCRIPTION),
        vi.StringStruct("FileVersion", version),
        vi.StringStruct("InternalName", internal_name),
        vi.StringStruct("OriginalFilename", original_filename),
        vi.StringStruct("ProductName", _PRODUCT_NAME),
        vi.StringStruct("ProductVersion", version),
    ]
    for name, value in EXTRA_STRINGS.items():
        strings.append(vi.StringStruct(name, str(value)))

    return vi.VSVersionInfo(
        ffi=vi.FixedFileInfo(filevers=quad, prodvers=quad),
        kids=[
            vi.StringFileInfo([vi.StringTable(_LANG_CODEPAGE, strings)]),
            vi.VarFileInfo([vi.VarStruct("Translation", list(_TRANSLATION))]),
        ],
    )
