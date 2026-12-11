"""tests/test_lhm_runtime_pick.py - .NET 运行时版本选择

背景（其他机器上必现的故障）：

    pythonnet 加载失败: Failed to create a .NET runtime (coreclr) using the parameters {}

根因：只设 ``PYTHONNET_RUNTIME=coreclr`` 时，pythonnet 调
``clr_loader.get_coreclr()`` 不指定版本，clr_loader 会**取已装运行时里版本
最高的那个**；拿它写 runtimeconfig 后再启动 .NET，版本不对（或那台机器上
根本没有这个运行时）就直接失败。

**当前默认已经不依赖 coreclr**：``_configure_runtime()`` 优先让 pythonnet 用
.NET Framework（netfx，Win10/11 自带），配上 LHM 的 net472 资产，用户机器
不需要安装任何 .NET。只有当系统没有 .NET Framework 或显式设置
``HWINFO_DOTNET_RUNTIME=coreclr`` 时，才走下面的 coreclr 选版本逻辑。

这里覆盖 coreclr 分支的选择逻辑（``_choose_runtime_spec()``）：
1. 有多个版本时**不**选最高；
2. 优先匹配 LHM DLL 的 TFM（net10 / net9 / net8），取其中最低；
3. 连匹配的 TFM 都没有时取最低版本；
4. 共享目录里有解析不了的坏目录时不要崩（要跳过）。
"""
import pytest

from utils.lhm import loader


class Spec:
    """与 clr_loader.util.runtime_spec.DotnetCoreRuntimeSpec 的接口对齐。"""

    def __init__(self, name, version, path="C:/dotnet"):
        self.name = name
        self.version = version
        self.path = path

    @property
    def version_info(self):
        base, _, suffix = self.version.partition("-")
        major, minor, patch = base.split(".")
        return (int(major), int(minor), int(patch), suffix)


@pytest.fixture()
def fake_find(monkeypatch):
    """把「系统已装运行时」换成固定列表，并屏蔽本机的自带运行时目录。"""
    box = {"specs": []}

    # 开发机/CI 里 build/dotnet-bundle 可能真实存在，会盖过系统列表
    monkeypatch.setattr(loader, "bundled_dotnet_root", lambda: "")

    def fake():
        from clr_loader.util import find as clr_find

        monkeypatch.setattr(clr_find, "find_runtimes", lambda: iter(box["specs"]))
        import clr_loader

        monkeypatch.setattr(clr_loader, "find_runtimes", lambda: iter(box["specs"]))

    def set_specs(versions):
        box["specs"] = [Spec("Microsoft.NETCore.App", v) for v in versions]
        fake()

    set_specs([])
    return set_specs


# ---------------------------------------------------------------- 选择逻辑


def test_prefers_matching_tfm_over_newest(fake_find):
    """coreclr 分支：装了 10.0 与 8.0 → 必须选 10.0（DLL 是 net10.0）。"""
    fake_find(["10.0.16", "8.0.34"])
    chosen = loader._choose_runtime_spec()
    assert chosen.version_info[:2] == (10, 0)


def test_no_net10_falls_back_to_lowest(fake_find):
    """对照机形态：只有 8.0 → 选 8.0（旧行为会选“最高”或直接失败）。"""
    fake_find(["8.0.34"])
    chosen = loader._choose_runtime_spec()
    assert chosen.version_info[:2] == (8, 0)


def test_lowest_within_matching_family(fake_find):
    fake_find(["10.0.16", "10.0.3"])
    assert loader._choose_runtime_spec().version_info[:3] == (10, 0, 3)


def test_never_picks_newest_when_tfm_absent(fake_find):
    """既没有 8/9/10 时退化为最低版本，绝不用“最高”。"""
    fake_find(["6.0.5", "7.0.9"])
    assert loader._choose_runtime_spec().version_info[:2] == (6, 0)


def test_ignores_unparsable_directories(fake_find, monkeypatch):
    """共享目录混入 `_10.0.16_off` 这类坏目录时不能整条链崩掉。"""

    class Broken(Spec):
        @property
        def version_info(self):
            raise ValueError("invalid literal for int() with base 10: '_10'")

    from clr_loader.util import find as clr_find

    specs = [Broken("Microsoft.NETCore.App", "_10.0.16_off"), Spec("Microsoft.NETCore.App", "8.0.34")]
    monkeypatch.setattr(clr_find, "find_runtimes", lambda: iter(specs))
    import clr_loader

    monkeypatch.setattr(clr_loader, "find_runtimes", lambda: iter(specs))

    chosen = loader._choose_runtime_spec()
    assert chosen is not None
    assert chosen.version_info[:2] == (8, 0)


def test_no_microsoft_netcore_app_returns_none(fake_find, monkeypatch):
    class Other(Spec):
        pass

    specs = [Other("Microsoft.WindowsDesktop.App", "8.0.34")]
    from clr_loader.util import find as clr_find

    monkeypatch.setattr(clr_find, "find_runtimes", lambda: iter(specs))
    import clr_loader

    monkeypatch.setattr(clr_loader, "find_runtimes", lambda: iter(specs))
    assert loader._choose_runtime_spec() is None


def test_empty_runtime_list_returns_none(fake_find):
    fake_find([])
    assert loader._choose_runtime_spec() is None


# ---------------------------------------------------------------- configure


def test_configure_sets_version_env(fake_find, monkeypatch):
    """``_configure_runtime`` 不自己初始化 .NET（那会把采样线程卡死），只写环境变量。"""
    import pythonnet

    fake_find(["10.0.16", "8.0.34"])
    monkeypatch.setenv("HWINFO_DOTNET_RUNTIME", "coreclr")
    monkeypatch.setattr(loader, "_has_netfx", lambda: False)
    monkeypatch.delenv("PYTHONNET_CORECLR_RUNTIME_VERSION", raising=False)
    monkeypatch.delenv("PYTHONNET_RUNTIME", raising=False)
    if getattr(pythonnet, "_LOADED", False):
        pytest.skip("本进程里 pythonnet 已加载，无法再配置")

    import sys

    if sys.platform != "win32":
        pytest.skip("仅 Windows 走 coreclr")

    assert loader._configure_runtime() is True
    import os

    assert os.environ["PYTHONNET_CORECLR_RUNTIME_VERSION"] == "10.0"
    assert os.environ["PYTHONNET_RUNTIME"] == "coreclr"


def test_configure_returns_false_without_runtimes(fake_find, monkeypatch):
    fake_find([])
    monkeypatch.delenv("HWINFO_DOTNET_RUNTIME", raising=False)
    monkeypatch.setattr(loader, "_has_netfx", lambda: False)
    monkeypatch.delenv("PYTHONNET_CORECLR_RUNTIME_VERSION", raising=False)
    assert loader._configure_runtime() is False


# ---------------------------------------------------------------- 自带运行时


def test_bundled_runtime_wins_over_system(fake_find, tmp_path, monkeypatch):
    """自带运行时（随 EXE 分发）优先：用户机器不装 .NET 也能跑。"""
    shared = tmp_path / "shared" / "Microsoft.NETCore.App" / "10.0.0"
    shared.mkdir(parents=True)
    (tmp_path / "host" / "fxr" / "10.0.0").mkdir(parents=True)

    monkeypatch.setattr(loader, "bundled_dotnet_root", lambda: str(tmp_path))
    chosen = loader._choose_runtime_spec()
    assert chosen.version_info[:3] == (10, 0, 0)
    assert str(tmp_path) in str(chosen.path)


def test_bundled_root_requires_host_fxr(tmp_path, monkeypatch):
    """只有 shared 没有 host/fxr 不算数（hostfxr 找不到就白搭）。"""
    (tmp_path / "shared" / "Microsoft.NETCore.App" / "10.0.0").mkdir(parents=True)
    monkeypatch.setenv("HWINFO_DOTNET_ROOT", str(tmp_path))
    monkeypatch.delenv("_MEIPASS", raising=False)
    assert loader.bundled_dotnet_root() != str(tmp_path)


def test_configure_sets_dotnet_root_for_bundled(tmp_path, monkeypatch):
    import pythonnet
    import sys

    if getattr(pythonnet, "_LOADED", False) or sys.platform != "win32":
        pytest.skip("本进程里 pythonnet 已加载 / 非 Windows")

    (tmp_path / "shared" / "Microsoft.NETCore.App" / "10.0.0").mkdir(parents=True)
    (tmp_path / "host" / "fxr" / "10.0.0").mkdir(parents=True)
    monkeypatch.setattr(loader, "bundled_dotnet_root", lambda: str(tmp_path))
    monkeypatch.setenv("HWINFO_DOTNET_RUNTIME", "coreclr")
    monkeypatch.delenv("DOTNET_ROOT", raising=False)

    assert loader._configure_runtime() is True
    import os

    assert os.environ["DOTNET_ROOT"] == str(tmp_path)
    assert os.environ["PYTHONNET_CORECLR_DOTNET_ROOT"] == str(tmp_path)
    assert os.environ["PYTHONNET_CORECLR_RUNTIME_VERSION"] == "10.0"


# ---------------------------------------------------------------- netfx（默认）


def test_configure_defaults_to_netfx(monkeypatch, fake_find):
    """默认路径：系统有 .NET Framework 就用它，不碰 coreclr、不设 DOTNET_ROOT。"""
    import pythonnet

    if getattr(pythonnet, "_LOADED", False):
        pytest.skip("本进程里 pythonnet 已加载，无法再配置")

    monkeypatch.delenv("HWINFO_DOTNET_RUNTIME", raising=False)
    monkeypatch.setattr(loader, "_has_netfx", lambda: True)
    monkeypatch.delenv("DOTNET_ROOT", raising=False)
    monkeypatch.delenv("PYTHONNET_CORECLR_RUNTIME_VERSION", raising=False)

    assert loader._configure_runtime() is True
    import os

    assert os.environ["PYTHONNET_RUNTIME"] == "netfx"
    # netfx 分支不应该留下 coreclr 的版本变量（否则 pythonnet 会拿错运行时）
    assert "PYTHONNET_CORECLR_RUNTIME_VERSION" not in os.environ
    assert "DOTNET_ROOT" not in os.environ


def test_configure_explicit_coreclr_ignores_netfx(monkeypatch, fake_find):
    import pythonnet

    if getattr(pythonnet, "_LOADED", False):
        pytest.skip("本进程里 pythonnet 已加载，无法再配置")

    fake_find(["10.0.16"])
    monkeypatch.setenv("HWINFO_DOTNET_RUNTIME", "coreclr")
    monkeypatch.setattr(loader, "_has_netfx", lambda: True)
    import sys

    if sys.platform != "win32":
        pytest.skip("仅 Windows 走 coreclr")

    assert loader._configure_runtime() is True
    import os

    assert os.environ["PYTHONNET_RUNTIME"] == "coreclr"


def test_lhm_runtime_dir_ships_net472_assets():
    """随 EXE 分发的 DLL 必须是 net472 资产（否则又得依赖 .NET 10）。"""
    import os

    dll = os.path.join(os.path.dirname(loader.__file__), "runtimes", "LibreHardwareMonitorLib.dll")
    assert os.path.isfile(dll)
    with open(dll, "rb") as f:
        head = f.read(2)
    assert head == b"MZ"  # 至少要是个 PE 文件
    # net472 资产体积明显小于 net10.0 版本（1.2MB vs 常见 2MB+），只是粗校验
    assert os.path.getsize(dll) < 3_000_000
