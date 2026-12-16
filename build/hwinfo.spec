# -*- mode: python ; coding: utf-8 -*-
# PyInstaller 打包配置：hwinfo 单文件 EXE
# 构建命令: pyinstaller --clean build/hwinfo.spec
import os

_ROOT = os.path.normpath(os.path.join(SPECPATH, ".."))

# 版本资源（EXE 属性里的文件版本 / 产品版本 / 描述）：版本号取自 pyproject.toml，
# 见 build/win_version.py。GUI 与 CLI 两个 spec 共用同一份。
import sys

sys.path.insert(0, SPECPATH)
from win_version import build_version_info  # noqa: E402

# 默认用 **.NET Framework 4.x（netfx）** 加载 LHM 的 net472 资产 ——
# .NET Framework 4.8 是 Windows 10/11 自带组件，用户机器不用装任何东西，
# 也不需要把这 90 多 MB 运行时打进 EXE。
#
# 只有在需要「完全不依赖 .NET Framework」时才设 HWINFO_BUNDLE_DOTNET=1：
# 那会把 tools/make_dotnet_bundle.py 生成的 .NET 10 运行时一起打包（EXE +40MB，
# 启动多 1 秒左右），并配合 HWINFO_DOTNET_RUNTIME=coreclr 使用。
_DOTNET_BUNDLE = os.path.join(_ROOT, 'build', 'dotnet-bundle')
_WITH_DOTNET = os.environ.get('HWINFO_BUNDLE_DOTNET') == '1'

_datas = [
    (os.path.join(_ROOT, 'data', 'pci.ids'), 'data'),
    (os.path.join(_ROOT, 'assets', 'hwinfo.ico'), 'assets'),
    # PawnIO 驱动安装器：用户机器不装任何东西，首次启动静默安装
    # （许可证允许原样分发；哈希在 utils/lhm/driver_install.py 里固定）
    (os.path.join(_ROOT, 'assets', 'pawnio', 'PawnIO_setup.exe'), 'assets/pawnio'),
    (os.path.join(_ROOT, 'config', 'default.yaml'), 'config'),
    # LHM 托管 DLL：必须整体平铺到 utils/lhm/runtimes，缺一个都会加载失败
    (os.path.join(_ROOT, 'utils', 'lhm', 'runtimes'), 'utils/lhm/runtimes'),
]
if _WITH_DOTNET and os.path.isdir(_DOTNET_BUNDLE):
    _datas.append((_DOTNET_BUNDLE, 'dotnet'))


a = Analysis(
    [os.path.join(_ROOT, 'main.py')],
    pathex=[_ROOT],
    binaries=[],
    datas=_datas,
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
        'utils.lhm.fan_pick',
        'utils.lhm.driver_status',
        'utils.lhm.driver_install',
        'utils.lhm.memory_info',
        'utils.lhm.gpu_info',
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
    version=build_version_info(_ROOT, 'HWInfo.exe', 'HWInfo'),
)

