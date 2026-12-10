# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：hwinfo 单文件 EXE
# 构建命令: pyinstaller --clean build/hwinfo.spec
import os

_ROOT = os.path.normpath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(_ROOT, 'main.py')],
    pathex=[_ROOT],
    binaries=[],
    datas=[
        (os.path.join(_ROOT, 'data', 'pci.ids'), 'data'),
        (os.path.join(_ROOT, 'assets', 'hwinfo.ico'), 'assets'),
        (os.path.join(_ROOT, 'config', 'default.yaml'), 'config'),
        # LHM 托管 DLL：必须整体平铺到 utils/lhm/runtimes，缺一个都会加载失败
        (os.path.join(_ROOT, 'utils', 'lhm', 'runtimes'), 'utils/lhm/runtimes'),
    ],
    hiddenimports=[
        'wmi',
        'pythoncom',
        'pynvml',
        'clr',
        'utils.lhm.loader',
        'utils.lhm.session',
        'utils.lhm.units',
        'utils.lhm.sensor_types',
        'utils.lhm.provider',
        'utils.verify_lhm',
        'utils.subprocess_safe',
        'collectors.os_info',
        'collectors.motherboard',
        'collectors.cpu',
        'collectors.memory',
        'collectors.gpu',
        'collectors.storage',
        'collectors.network',
        'collectors.audio',
        'collectors.monitor',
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
    name='HWInfo',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # 禁用 UPX：UPX 加壳的 DLL 加载时执行解压 stub，
                        # 且杀毒软件会对 UPX 文件深度扫描，导致启动卡顿/误报
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,          # GUI 程序，无控制台窗口
    # 双击即请求管理员权限：CPU 温度/功耗、主板 SuperIO、SSD SMART 等
    # 传感器必须提权才能读取（非管理员下 463→610 个传感器差异见
    # docs/lhm-integration.md）。提权后 Python 侧无需任何额外代码。
    #
    # 是否弹 UAC 取决于系统策略：
    #   组策略「管理员批准模式」+ 「不提示直接提升」（ConsentPromptBehaviorAdmin=0）
    #   → 双击静默提权，无弹窗（Coke 本机即此设置）
    #   默认 Windows 设置 → 会出现一次 UAC 确认框，这是系统行为，程序无法绕过
    uac_admin=True,
    disable_windowed_traceback=False,
    icon=os.path.join(_ROOT, 'assets', 'hwinfo.ico'),
)


