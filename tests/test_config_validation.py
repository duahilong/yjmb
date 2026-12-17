"""
tests/test_config_validation.py - 配置层校验与保存（第三轮审查 TOP 1）

覆盖：
1. ``config.validate`` 的结构收敛与取值强制转换；
2. ``config.settings.Settings``：坏配置不再崩、timeout 钳制、parallel 严格布尔、
   显式 ``--config`` 不可用时可被发现；
3. ``gui.prefs``：5 类「手改坏配置」不再抛异常、已知键类型收敛、
   ``save_all`` 一次读写并保留注释 / 其它段落 / 未知键；
4. ``core.manager.collect(settings=...)`` 把配置透传给 LHM 批次（``--config`` 对 LHM 段生效）；
5. CLI 对不可用的 ``--config`` 以退出码 2 结束。
"""
import pytest

from config.settings import Settings
from config.validate import (
    coerce_bool,
    coerce_choice,
    coerce_int,
    validate_config,
)


# ---------------------------------------------------------------- validate

def test_validate_config_keeps_valid_mapping():
    data, problems = validate_config({"display": {"cpu": False}, "custom": 1})
    assert data == {"display": {"cpu": False}, "custom": 1}
    assert problems == []


def test_validate_config_none_is_empty_without_problems():
    data, problems = validate_config(None)
    assert data == {}
    assert problems == []


@pytest.mark.parametrize("raw", [["- a"], "hello", 3, True])
def test_validate_config_rejects_non_mapping_root(raw):
    data, problems = validate_config(raw, source="x.yaml")
    assert data == {}
    assert len(problems) == 1
    assert "顶层必须是键值映射" in problems[0]


@pytest.mark.parametrize("section", ["display", "output", "collect", "lhm", "gui", "fan_mapping"])
def test_validate_config_drops_non_dict_section(section):
    data, problems = validate_config({section: 5, "other": {"keep": True}})
    assert section not in data
    assert data["other"] == {"keep": True}
    assert any(f"段 '{section}'" in p for p in problems)


def test_coerce_int_clamps_and_reports():
    assert coerce_int(15, 10, 3, 120) == (15, False)
    assert coerce_int("abc", 10, 3, 120) == (10, True)
    assert coerce_int(0, 10, 3, 120) == (3, True)
    assert coerce_int(999, 10, 3, 120) == (120, True)
    assert coerce_int(True, 10, 3, 120) == (10, True)      # bool 不当数字
    assert coerce_int(None, 10) == (10, True)


def test_coerce_bool_is_strict():
    assert coerce_bool(False, True) == (False, False)
    assert coerce_bool("false", True) == (False, False)     # 以前是 truthy，关不掉并行
    assert coerce_bool("YES", False) == (True, False)
    assert coerce_bool(0, True) == (False, False)
    assert coerce_bool("maybe", True) == (True, True)


def test_coerce_choice_falls_back():
    assert coerce_choice("never", ("auto", "always", "never"), "auto") == ("never", False)
    assert coerce_choice("rainbow", ("auto", "always", "never"), "auto") == ("auto", True)


# ---------------------------------------------------------------- Settings

def _write(tmp_path, text: str):
    path = tmp_path / "config.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_settings_timeout_is_clamped(tmp_path):
    assert Settings(config_path=str(_write(tmp_path, "collect:\n  timeout: 15\n"))).get_timeout() == 15
    assert Settings(config_path=str(_write(tmp_path, "collect:\n  timeout: abc\n"))).get_timeout() == 10
    assert Settings(config_path=str(_write(tmp_path, "collect:\n  timeout: 0\n"))).get_timeout() == 3
    assert Settings(config_path=str(_write(tmp_path, "collect:\n  timeout: 999\n"))).get_timeout() == 120


def test_settings_parallel_is_strict_bool(tmp_path):
    assert Settings(config_path=str(_write(tmp_path, "collect:\n  parallel: 'false'\n"))).is_parallel() is False
    assert Settings(config_path=str(_write(tmp_path, "collect:\n  parallel: maybe\n"))).is_parallel() is True


def test_settings_survives_broken_structures(tmp_path):
    for text in ("- a\n- b\n", "hello\n", "gui: 3\n", "display: 5\n"):
        settings = Settings(config_path=str(_write(tmp_path, text)))
        assert settings.get_timeout() == 10
        assert settings.is_parallel() is True
        assert settings.is_display_enabled("cpu") is True
        assert settings.warnings          # 有问题被记录下来，而不是抛异常


def test_settings_color_mode_validated(tmp_path):
    settings = Settings(config_path=str(_write(tmp_path, "output:\n  color: rainbow\n")))
    assert settings.get_color_mode() == "auto"
    assert any("output.color" in w for w in settings.warnings)


def test_settings_reports_explicit_config_problems(tmp_path):
    missing = Settings(config_path=str(tmp_path / "nope.yaml"))
    assert missing.explicit_config_error
    assert "不存在" in missing.explicit_config_error

    broken = Settings(config_path=str(_write(tmp_path, "display: [unclosed\n")))
    assert broken.explicit_config_error
    assert "解析失败" in broken.explicit_config_error


# ---------------------------------------------------------------- gui.prefs

@pytest.fixture
def prefs_file(tmp_path, monkeypatch):
    """把 gui.prefs 的用户配置路径指到临时文件。"""
    from gui import prefs

    path = tmp_path / "config.yaml"
    monkeypatch.setattr(prefs, "get_user_config_path", lambda: str(path))
    return path


@pytest.mark.parametrize("text", [
    "- a\n- b\n",          # 根是列表
    "hello\n",             # 根是标量
    "gui: 3\n",            # gui 段是标量
    "gui:\n  - 1\n",       # gui 段是列表
    "display: 5\n",        # display 段是标量
])
def test_prefs_survives_broken_config(prefs_file, text):
    from gui import prefs

    prefs_file.write_text(text, encoding="utf-8")
    # 以前这五种都会抛 AttributeError / TypeError（GUI 表现为"双击没反应"）
    gui = prefs.gui_prefs()
    assert gui["theme"] in ("light", "dark", "system")
    assert gui["density"] in ("compact", "standard", "large")
    assert isinstance(gui["show_empty"], bool)
    assert prefs.display_map()["cpu"] is True
    assert prefs.get_timeout() == 10
    assert prefs.get_parallel() is True
    assert prefs.config_problems()


def test_prefs_coerces_known_gui_keys(prefs_file):
    from gui import prefs

    prefs_file.write_text(
        "gui:\n  theme: 3\n  density: huge\n  show_empty: 'yes'\n", encoding="utf-8"
    )
    gui = prefs.gui_prefs()
    assert gui["theme"] == "system"
    assert gui["density"] == "standard"
    assert gui["show_empty"] is True


def test_prefs_timeout_and_parallel_match_settings(prefs_file):
    from gui import prefs

    prefs_file.write_text("collect:\n  timeout: abc\n  parallel: 'false'\n", encoding="utf-8")
    assert prefs.get_timeout() == 10
    assert prefs.get_parallel() is False


def test_save_all_preserves_comments_and_other_sections(prefs_file):
    from gui import prefs

    prefs_file.write_text(
        "# 我的手写注释\n"
        "lhm:\n"
        "  enabled: false      # 行内注释也要留着\n"
        "gui:\n"
        "  theme: light\n"
        "  custom_key: keep-me\n",
        encoding="utf-8",
    )
    assert prefs.save_all({
        "gui": {"theme": "dark"},
        "collect": {"timeout": 42},
    }) is True

    text = prefs_file.read_text(encoding="utf-8")
    assert "# 我的手写注释" in text                 # 顶层注释保留
    assert "lhm:" in text and "enabled: false" in text   # 其它段落保留
    assert "custom_key: keep-me" in text            # 未知键不被抹掉
    assert "theme: dark" in text                    # 目标段落被更新
    assert "timeout: 42" in text
    # 读回来也一致
    assert prefs.gui_prefs()["theme"] == "dark"
    assert prefs.get_timeout() == 42


def test_save_all_replaces_non_dict_section(prefs_file):
    from gui import prefs

    prefs_file.write_text("gui: 3\ndisplay:\n  cpu: true\n", encoding="utf-8")
    assert prefs.save_all({"gui": {"theme": "dark"}}) is True
    assert prefs.gui_prefs()["theme"] == "dark"
    assert prefs.display_map()["cpu"] is True


# ---------------------------------------------------------------- manager / CLI

def test_manager_passes_settings_to_lhm_batch(monkeypatch):
    import core.manager as manager_mod
    from core.base import BaseCollector

    captured = {}

    class FakeBatch:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_lhm_batch(categories, enable_sensors=None, settings=None):
        captured["settings"] = settings
        return FakeBatch()

    monkeypatch.setattr(manager_mod, "_lhm_batch", fake_lhm_batch)

    sentinel = Settings(config_path=None)
    mgr = manager_mod.CollectorManager()

    class _Trivial(BaseCollector):
        name = "trivial"
        label = "测试"
        order = 1

        def collect(self) -> dict:
            return {"ok": True}

    mgr.register(_Trivial())
    mgr.collect(categories=["trivial"], parallel=False, settings=sentinel)
    assert captured["settings"] is sentinel


def test_cli_exits_2_on_missing_config(tmp_path, capsys):
    from cli.app import run_cli

    with pytest.raises(SystemExit) as exc:
        run_cli(["--config", str(tmp_path / "nope.yaml"), "cpu"])
    assert exc.value.code == 2
    assert "不存在" in capsys.readouterr().err


def test_cli_exits_2_on_unparsable_config(tmp_path, capsys):
    from cli.app import run_cli

    path = tmp_path / "bad.yaml"
    path.write_text("display: [unclosed\n", encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        run_cli(["--config", str(path), "cpu"])
    assert exc.value.code == 2
    assert "解析失败" in capsys.readouterr().err
