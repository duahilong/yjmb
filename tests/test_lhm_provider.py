"""
tests/test_lhm_provider.py - LHM 共享批次与 CPU 字段接入测试

重点验证降级行为：LHM 不可用 / 配置关闭 / 字段缺失时，必须退回 WMI，
而不是把空值或 0 写进结果。
"""
import pytest

from utils.lhm import provider


@pytest.fixture(autouse=True)
def clean_provider():
    provider.reset()
    yield
    provider.reset()


# ---------------------------------------------------------------- 批次生命周期


def test_no_batch_returns_nothing():
    assert provider.is_active() is False
    assert provider.snapshot() is None
    assert provider.smbios() == {}
    assert provider.first_processor() is None


def test_nested_batches_share_depth(monkeypatch):
    """嵌套 open 只增加计数，最外层退出才关闭。"""
    opened = []
    closed = []

    class FakeSession:
        available = True
        error = ""
        is_admin = False

        def __init__(self, categories=(), enable_sensors=False, sensor_groups=None):
            opened.append(tuple(categories))

        def refresh(self):
            return "snapshot"

        def read_smbios(self):
            return {"processors": [{"version": "X"}]}

        def close(self):
            closed.append(True)

    monkeypatch.setattr(provider, "LhmSession", FakeSession)

    outer = provider.open_batch(["cpu"])
    inner = provider.open_batch(["cpu"])
    assert len(opened) == 1, "嵌套不应重复 Open"
    assert provider.is_active() is True

    inner.__exit__(None, None, None)
    assert provider.is_active() is True, "内层退出不应关闭会话"

    outer.__exit__(None, None, None)
    assert provider.is_active() is False
    assert len(closed) == 1


def test_batch_not_started_does_not_decrement(monkeypatch):
    """未真正开启的句柄退出时不能误减深度。"""
    provider.open_batch(["cpu"])
    provider.LhmBatch(False).__exit__(None, None, None)
    assert provider._depth == 1


def test_snapshot_cached_within_batch(monkeypatch):
    """同一批次内默认只刷新一次。"""
    calls = []

    class FakeSession:
        available = True
        error = ""
        is_admin = False

        def __init__(self, categories=(), enable_sensors=False, sensor_groups=None):
            pass

        def refresh(self):
            calls.append(1)
            return f"snap{len(calls)}"

        def read_smbios(self):
            return {}

        def close(self):
            pass

    monkeypatch.setattr(provider, "LhmSession", FakeSession)

    with provider.open_batch(["cpu"]):
        first = provider.snapshot()
        second = provider.snapshot()
        third = provider.snapshot(refresh=True)

    assert first == second
    assert third != first
    assert len(calls) == 2


def test_smbios_cached_within_batch(monkeypatch):
    calls = []

    class FakeSession:
        available = True
        error = ""
        is_admin = False

        def __init__(self, categories=(), enable_sensors=False, sensor_groups=None):
            pass

        def refresh(self):
            return None

        def read_smbios(self):
            calls.append(1)
            return {"processors": [{"version": "X"}]}

        def close(self):
            pass

    monkeypatch.setattr(provider, "LhmSession", FakeSession)

    with provider.open_batch(["cpu"]):
        provider.smbios()
        provider.smbios()

    assert len(calls) == 1


def test_unavailable_session_returns_none(monkeypatch):
    class DeadSession:
        available = False
        error = "boom"
        is_admin = False

        def __init__(self, categories=(), enable_sensors=False, sensor_groups=None):
            pass

        def refresh(self):
            raise AssertionError("不可用时不应刷新")

        def read_smbios(self):
            raise AssertionError("不可用时不应读 SMBIOS")

        def close(self):
            pass

    monkeypatch.setattr(provider, "LhmSession", DeadSession)

    with provider.open_batch(["cpu"]):
        assert provider.is_active() is False
        assert provider.snapshot() is None
        assert provider.smbios() == {}
        assert provider.error() == "boom"


# ---------------------------------------------------------------- CPU 字段接入


def _cpu_values(monkeypatch, processor):
    """在伪造批次下调用 CPU 的 LHM 读取函数。"""
    from collectors.cpu import _read_from_lhm

    class FakeSession:
        available = True
        error = ""
        is_admin = False

        def __init__(self, categories=(), enable_sensors=False, sensor_groups=None):
            pass

        def refresh(self):
            return None

        def read_smbios(self):
            return {"processors": [processor] if processor else []}

        def close(self):
            pass

    monkeypatch.setattr(provider, "LhmSession", FakeSession)
    with provider.open_batch(["cpu"]):
        return _read_from_lhm()


def test_cpu_fields_from_smbios(monkeypatch):
    values = _cpu_values(monkeypatch, {
        "version": "Intel(R) Core(TM) i7-13700K",
        "socket": "LGA1700",
        "core_count": 16,
        "thread_count": 24,
        # 以下字段不在白名单，必须被丢弃
        "current_speed_mhz": 4800,
        "max_speed_mhz": 8500,
        "l3_handle": 78,
    })
    assert values == {
        "名称": "Intel(R) Core(TM) i7-13700K",
        "插槽": "LGA1700",
        "核心数": 16,
        "线程数": 24,
    }


def test_cpu_zero_and_empty_values_are_dropped(monkeypatch):
    """SMBIOS 里 0 / 空串表示未提供，不能覆盖 WMI 值。"""
    values = _cpu_values(monkeypatch, {
        "version": "",
        "socket": None,
        "core_count": 0,
        "thread_count": 0,
    })
    assert values == {}


def test_cpu_without_processor_record(monkeypatch):
    assert _cpu_values(monkeypatch, None) == {}


def test_cpu_without_batch_uses_wmi(monkeypatch):
    from collectors.cpu import _read_from_lhm

    assert provider.is_active() is False
    assert _read_from_lhm() == {}


def test_cpu_collector_falls_back_when_lhm_missing():
    """真实采集：无论 LHM 是否可用，字段都必须齐全。"""
    from collectors.cpu import CPUCollector

    data = CPUCollector().collect()
    for key in ("名称", "插槽", "核心数", "线程数", "架构", "基础频率_MHz"):
        assert key in data
    assert data["核心数"]
    assert data["线程数"]

