"""tools/make_dotnet_bundle.py - 组装随 EXE 分发的 .NET 运行时（自包含）

目标：**用户机器不装任何 .NET 也能用**。做法是把官方 Runtime 包解到
``build/dotnet-bundle``，由 PyInstaller 打进单文件 EXE，运行时通过
``DOTNET_ROOT`` 指过去（见 ``utils/lhm/loader.py``）。

布局（hostfxr 只认这一种结构）：

    build/dotnet-bundle/
      host/fxr/<版本>/hostfxr.dll  + 同目录的核心原生库
      shared/Microsoft.NETCore.App/<版本>/*.dll

只用 ``Microsoft.NETCore.App.Runtime``（.NET 10 控制台运行时）：
LHM 是纯 ``net10.0`` 类库，不引用 WPF/WinForms，实测不需要
``Microsoft.WindowsDesktop.App``（能省 ~35MB 打包体积）。

用法：

    python tools/make_dotnet_bundle.py                # 缺什么装什么
    python tools/make_dotnet_bundle.py --force        # 强制重新下载
    python tools/make_dotnet_bundle.py --version 10.0.25
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NUGET = "https://api.nuget.org/v3-flatcontainer"
PACKAGE = "microsoft.netcore.app.runtime.win-x64"
#: 与 utils/lhm/runtimes 里 LHM DLL 的 TFM 对齐
DEFAULT_VERSION = "10.0.25"


def _bundle_dir() -> Path:
    return ROOT / "build" / "dotnet-bundle"


def _download(version: str) -> Path:
    url = f"{NUGET}/{PACKAGE}/{version}/{PACKAGE}.{version}.nupkg"
    target = Path(tempfile.gettempdir()) / f"{PACKAGE}.{version}.nupkg"
    if target.is_file() and target.stat().st_size > 10_000_000:
        print(f"[skip] 已有下载缓存 {target}")
        return target
    print(f"[get ] {url}")
    with urllib.request.urlopen(url, timeout=300) as resp, open(target, "wb") as f:
        shutil.copyfileobj(resp, f)
    print(f"[ok  ] {target.stat().st_size / 1024 / 1024:.1f} MB")
    return target


def _extract(nupkg: Path) -> Path:
    unpacked = Path(tempfile.mkdtemp(prefix="dotnet-pack-"))
    with zipfile.ZipFile(nupkg) as zf:
        zf.extractall(unpacked)
    return unpacked / "runtimes" / "win-x64"


def _copy_tree(src: Path, dst: Path) -> int:
    count = 0
    dst.mkdir(parents=True, exist_ok=True)
    for item in sorted(src.iterdir()):
        if not item.is_file():
            continue
        # 语言附属资源（*.resources.dll 与语言子目录）用不上，跳过省体积
        if item.name.endswith(".resources.dll"):
            continue
        shutil.copy2(item, dst / item.name)
        count += 1
    return count


def build(version: str = DEFAULT_VERSION, force: bool = False) -> int:
    bundle = _bundle_dir()
    shared = bundle / "shared" / "Microsoft.NETCore.App" / version
    fxr = bundle / "host" / "fxr" / version
    if not force and fxr.is_dir() and shared.is_dir():
        print(f"[skip] 已存在 {bundle}（--force 可重建）")
        return 0

    src = _extract(_download(version))
    lib = src / "lib" / "net10.0"
    native = src / "native"
    if not lib.is_dir() or not native.is_dir():
        print(f"[err ] 包结构不符合预期: {src}")
        return 1

    if force and bundle.exists():
        shutil.rmtree(bundle)
    # hostfxr 只会扫 <root>/host/fxr/*/hostfxr.dll，同目录必须带上它依赖的原生库
    n_fxr = _copy_tree(native, fxr)
    n_lib = _copy_tree(lib, shared)
    n_native = _copy_tree(native, shared)
    total = sum(f.stat().st_size for f in bundle.rglob("*") if f.is_file())
    print(f"[ok  ] host/fxr: {n_fxr} 个文件 | shared lib: {n_lib} | shared native: {n_native}")
    print(f"[ok  ] {bundle} 共 {total / 1024 / 1024:.1f} MB")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="组装随 EXE 分发的 .NET 运行时")
    parser.add_argument("--version", default=os.environ.get("HWINFO_DOTNET_VERSION", DEFAULT_VERSION))
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    return build(args.version, args.force)


if __name__ == "__main__":
    raise SystemExit(main())
