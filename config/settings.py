"""
config/settings.py - 配置管理器
"""
import os
import sys

# 项目根目录
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def get_default_config_path() -> str:
    """默认配置路径：源码取项目目录，打包取 _MEIPASS。"""
    root = getattr(sys, "_MEIPASS", None) or _PROJECT_ROOT
    return os.path.join(root, "config", "default.yaml")


def get_user_config_path() -> str:
    """
    用户配置文件路径：
    - 开发模式: <项目根>/config.yaml
    - 打包模式: EXE 同目录/config.yaml
      （_MEIPASS 为临时解压目录，每次启动都变化，写入会随进程退出丢失）
    """
    if getattr(sys, "_MEIPASS", None):
        return os.path.join(os.path.dirname(sys.executable), "config.yaml")
    return os.path.join(_PROJECT_ROOT, "config.yaml")


class Settings:
    """配置管理器"""

    def __init__(self, config_path: str = None):
        """
        加载配置。
        config_path: 用户指定的配置文件路径（--config 参数）。
                     None 则使用默认查找逻辑。
        """
        self._config: dict = {}
        self._load(config_path)

    def _load(self, config_path: str = None) -> None:
        """加载配置文件"""
        # 1. 加载默认配置
        default_path = get_default_config_path()
        self._config = self._load_yaml(default_path) or {}

        # 2. 加载用户配置（覆盖默认）
        if config_path:
            user_config = self._load_yaml(config_path)
        else:
            # 默认查找用户可写位置下的 config.yaml
            user_config = self._load_yaml(get_user_config_path())

        if user_config:
            self._merge(self._config, user_config)

    def _load_yaml(self, path: str) -> dict | None:
        """加载 YAML 文件"""
        if not path or not os.path.exists(path):
            return None
        try:
            import yaml
            with open(path, "r", encoding="utf-8") as f:
                return yaml.safe_load(f) or {}
        except ImportError:
            # PyYAML 未安装，返回 None
            return None
        except Exception:
            return None

    def _merge(self, base: dict, override: dict) -> None:
        """递归合并配置（override 覆盖 base）"""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._merge(base[key], value)
            else:
                base[key] = value

    def is_display_enabled(self, category: str) -> bool:
        """某类别是否启用显示"""
        return self._config.get("display", {}).get(category, True)

    def get_color_mode(self) -> str:
        """返回颜色模式: 'auto' / 'always' / 'never'"""
        return self._config.get("output", {}).get("color", "auto")

    def get_unicode_mode(self) -> str:
        """返回 Unicode 模式: 'auto' / 'always' / 'never'"""
        return self._config.get("output", {}).get("unicode", "auto")

    def get_timeout(self) -> int:
        """返回单模块超时秒数"""
        return self._config.get("collect", {}).get("timeout", 10)

    def is_parallel(self) -> bool:
        """是否并行采集"""
        return self._config.get("collect", {}).get("parallel", True)

    # ---------------------------------------------------------------- LHM

    def _lhm(self) -> dict:
        section = self._config.get("lhm")
        return section if isinstance(section, dict) else {}

    def is_lhm_enabled(self) -> bool:
        """是否启用 LibreHardwareMonitorLib 数据源"""
        return bool(self._lhm().get("enabled", True))

    def is_lhm_fallback_enabled(self) -> bool:
        """LHM 不可用时是否回退到 WMI"""
        return bool(self._lhm().get("fallback_to_wmi", True))

    def lhm_groups(self) -> list[str]:
        """需要开启的 LHM 硬件组"""
        groups = self._lhm().get("groups")
        if not isinstance(groups, list) or not groups:
            return ["cpu", "motherboard", "memory", "gpu", "storage"]
        return [str(g) for g in groups]

    def lhm_open_timeout(self) -> int:
        """首次打开 Computer 的软超时提示阈值（秒）"""
        try:
            return int(self._lhm().get("open_timeout", 15))
        except (TypeError, ValueError):
            return 15

    def apply_cli_overrides(self, args) -> None:
        """将命令行参数覆盖到配置中"""
        if getattr(args, "no_color", False):
            self._config.setdefault("output", {})["color"] = "never"
