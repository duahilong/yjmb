# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：HWInfo CLI 验证版（带控制台，用于打包后自检）
# 构建命令: pyinstaller --clean build/hwinfo-cli.spec
#
# 用途：单文件 GUI 版 console=False，看不到 --debug 的 LHM 诊断输出。
# 这个变体专门用来验证「打包后的 EXE 里 pythonnet + coreclr 能否加载 LHM」。
import os

_ROOT = os.path.normpath(os.path.join(SPECPATH, ".."))

# 版本资源：与 GUI 版共用 build/win_version.py，版本号取自 pyproject.toml
import sys

sys.path.insert(0, SPECPATH)
from win_version import build_version_info  # noqa: E402

a = Analysis(
    [os.path.join(_ROOT, 'main.py')],
    pathex=[_ROOT],
    binaries=[],
    datas=[
        (os.path.join(_ROOT, 'data', 'pci.ids'), 'data'),
        (os.path.join(_ROOT, 'config', 'default.yaml'), 'config'),
        (os.path.join(_ROOT, 'utils', 'lhm', 'runtimes'), 'utils/lhm/runtimes'),
        (os.path.join(_ROOT, 'assets', 'pawnio', 'PawnIO_setup.exe'), 'assets/pawnio'),
    ] + (
        [(os.path.join(_ROOT, 'build', 'dotnet-bundle'), 'dotnet')]
        if (os.environ.get('HWINFO_BUNDLE_DOTNET') == '1'
            and os.path.isdir(os.path.join(_ROOT, 'build', 'dotnet-bundle'))) else []
    ),
    hiddenimports=[
        'wmi',
        'pythoncom',
        'pynvml',
        'clr',
        'utils.lhm.loader',
        'utils.lhm.session',
        'utils.lhm.provider',
        'utils.lhm.units',
        'utils.lhm.sensor_types',
        'utils.subprocess_safe',
        'utils.verify_lhm',
        'collectors.os_info',
        'collectors.motherboard',
        'collectors.cpu',
        'collectors.memory',
        'collectors.gpu',
        'collectors.storage',
        'collectors.network',
        'collectors.audio',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=['tkinter'],
    noarchive=False,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name='HWInfoCLI',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    version=build_version_info(_ROOT, 'HWInfoCLI.exe', 'HWInfoCLI'),
)
