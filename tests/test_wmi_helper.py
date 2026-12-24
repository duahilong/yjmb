"""
tests/test_wmi_helper.py - WMI 日期解析 + `import wmi` 自愈测试
"""
import pickle

import pytest

from utils import wmi_helper
from utils.wmi_helper import parse_wmi_datetime, parse_wmi_date_only


def _gencache_error(tmp_path):
    """造一个「最后一帧落在 ``win32com/client/gencache.py``」的真实 pickle 异常。

    用 ``compile(..., filename)`` 伪造源码文件名，异常就是真的
    ``_pickle.UnpicklingError: invalid load key, '\x00'.``（与现场截图一致）。
    """
    source = "import pickle\ndef boom():\n    pickle.loads(b'\\x00')\n"
    filename = str(tmp_path / "win32com" / "client" / "gencache.py")
    namespace = {}
    exec(compile(source, filename, "exec"), namespace)
    with pytest.raises(pickle.UnpicklingError) as info:
        namespace["boom"]()
    return info.value


class TestImportWmiSelfHeal:
    """pywin32 gencache 缓存（``%TEMP%\\gen_py\\<版本>\\dicts.dat``）损坏时的自愈。"""

    @pytest.fixture
    def dicts(self, monkeypatch, tmp_path):
        """把 ``win32com.__gen_path__`` 指到临时目录，并放一份全 0 的坏缓存。"""
        import win32com

        gen_py = tmp_path / "gen_py"
        gen_py.mkdir()
        path = gen_py / "dicts.dat"
        path.write_bytes(b"\x00" * 10)
        monkeypatch.setattr(win32com, "__gen_path__", str(gen_py))
        monkeypatch.setattr(wmi_helper, "_gencache_heal_attempted", False)
        return path

    def test_happy_path_does_not_touch_cache(self, dicts, monkeypatch):
        """正常路径：直接返回模块，不删缓存、不置自愈标记。"""
        sentinel = object()
        monkeypatch.setattr(wmi_helper, "_do_import_wmi", lambda: sentinel)

        assert wmi_helper.import_wmi() is sentinel
        assert dicts.exists()
        assert wmi_helper._gencache_heal_attempted is False

    def test_corrupt_cache_heals_once(self, dicts, monkeypatch, tmp_path):
        """失败点在 gencache 里 → 删掉 dicts.dat 重试一次并成功。"""
        sentinel = object()
        calls = []

        def fake_import():
            calls.append(1)
            if len(calls) == 1:
                raise _gencache_error(tmp_path)
            return sentinel

        monkeypatch.setattr(wmi_helper, "_do_import_wmi", fake_import)

        assert wmi_helper.import_wmi() is sentinel
        assert len(calls) == 2, "应该重试一次"
        assert not dicts.exists(), "坏缓存应被删除"
        assert wmi_helper._gencache_heal_attempted is True

    def test_other_import_error_is_not_healed(self, dicts, monkeypatch):
        """失败点不在 gencache（缺依赖等）→ 原样抛出，绝不删缓存。"""
        def fake_import():
            raise ImportError("No module named 'wmi'")

        monkeypatch.setattr(wmi_helper, "_do_import_wmi", fake_import)

        with pytest.raises(ImportError):
            wmi_helper.import_wmi()
        assert dicts.exists()
        assert wmi_helper._gencache_heal_attempted is False

    def test_heal_attempted_only_once(self, dicts, monkeypatch, tmp_path):
        """已经自愈过一次 → 不再删缓存、不再重试（避免删-重建循环）。"""
        monkeypatch.setattr(wmi_helper, "_gencache_heal_attempted", True)
        calls = []

        def fake_import():
            calls.append(1)
            raise _gencache_error(tmp_path)

        monkeypatch.setattr(wmi_helper, "_do_import_wmi", fake_import)

        with pytest.raises(pickle.UnpicklingError):
            wmi_helper.import_wmi()
        assert len(calls) == 1
        assert dicts.exists()

    def test_second_failure_gives_actionable_error(self, dicts, monkeypatch, tmp_path):
        """删完仍然失败 → 抛带完整路径的可执行文案，并保留原始异常。"""
        def fake_import():
            raise _gencache_error(tmp_path)

        monkeypatch.setattr(wmi_helper, "_do_import_wmi", fake_import)

        with pytest.raises(RuntimeError) as info:
            wmi_helper.import_wmi()

        message = str(info.value)
        assert str(dicts) in message, "文案里必须带缓存文件完整路径"
        assert "gen_py" in message
        assert isinstance(info.value.__cause__, pickle.UnpicklingError)
        assert not dicts.exists()

    def test_is_gencache_failure_only_matches_gencache_frames(self, tmp_path):
        """判定看 traceback 最后一帧：gencache 帧为真，其它帧为假。"""
        assert wmi_helper._is_gencache_failure(_gencache_error(tmp_path)) is True

        with pytest.raises(ValueError) as info:
            raise ValueError("别的失败")
        assert wmi_helper._is_gencache_failure(info.value) is False


class TestParseWmiDatetime:
    def test_full_datetime(self):
        result = parse_wmi_datetime("20240315102030.123456+480")
        assert result == "2024-03-15 10:20:30"

    def test_date_with_stars(self):
        """只有日期部分有效，时间部分为星号"""
        result = parse_wmi_datetime("20240926******.******+***")
        assert result == "2024-09-26"

    def test_date_only_8chars(self):
        result = parse_wmi_datetime("20250101")
        assert result == "2025-01-01"

    def test_none_input(self):
        assert parse_wmi_datetime(None) is None

    def test_empty_string(self):
        assert parse_wmi_datetime("") is None

    def test_short_string(self):
        """短于8位的字符串原样返回"""
        result = parse_wmi_datetime("2024")
        assert result == "2024"

    def test_zero_padded(self):
        result = parse_wmi_datetime("20250301080509.000000+480")
        assert result == "2025-03-01 08:05:09"


class TestParseWmiDateOnly:
    def test_full_datetime_returns_date(self):
        result = parse_wmi_date_only("20240315102030.123456+480")
        assert result == "2024-03-15"

    def test_date_only(self):
        result = parse_wmi_date_only("20240926******.******+***")
        assert result == "2024-09-26"

    def test_none(self):
        assert parse_wmi_date_only(None) is None

    def test_short_returns_as_is(self):
        """短字符串无法截取10位，返回原值"""
        result = parse_wmi_date_only("2024")
        assert result == "2024"
