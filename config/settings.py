"""
config/settings.py - 配置管理器
"""
import os
import sys

from config.validate import coerce_bool, coerce_choice, coerce_int, validate_config

# 项目根目录
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

#: 采集超时的合法范围（与设置页 QSpinBox 的 3~120 保持一致）
TIMEOUT_RANGE = (3, 120)
#: 输出模式的合法取值
COLOR_MODES = ("auto", "always", "never")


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
        #: 加载/取值过程中发现的问题（CLI 打 stderr、GUI 可提示）；不去重外的重复由 _warn 拦掉
        self.warnings: list[str] = []
        self._warned: set[str] = set()
        #: 显式指定的配置文件（``--config``）本身不可用时的原因；None 表示没问题
        self.explicit_config_error: str | None = None
        self._load(config_path)

    def _warn(self, message: str) -> None:
        """记录一条问题（同一句话只记一次，避免每个取值点重复刷屏）。"""
        if message not in self._warned:
            self._warned.add(message)
            self.warnings.append(message)

    def _load(self, config_path: str = None) -> None:
        """加载配置文件"""
        # 1. 加载默认配置
        default_path = get_default_config_path()
        default_cfg, problems = validate_config(
            self._load_yaml(default_path), source=default_path
        )
        for problem in problems:
            self._warn(problem)
        self._config = default_cfg

        # 2. 加载用户配置（覆盖默认）
        explicit = bool(config_path)
        if config_path:
            user_path = config_path
        else:
            # 默认查找用户可写位置下的 config.yaml
            user_path = get_user_config_path()

        user_raw = self._load_yaml(user_path)
        if user_raw is None:
            if explicit and not os.path.exists(user_path):
                self.explicit_config_error = f"{user_path}: 指定的配置文件不存在"
                self._warn(f"{self.explicit_config_error}，已使用默认配置")
            elif os.path.exists(user_path):
                message = f"{user_path}: 配置文件解析失败（YAML 语法错误？）"
                if explicit:
                    self.explicit_config_error = message
                self._warn(f"{message}，已使用默认配置")
        user_config, problems = validate_config(user_raw, source=user_path)
        for problem in problems:
            self._warn(problem)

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
        value = self._config.get("display", {}).get(category, True)
        enabled, corrected = coerce_bool(value, True)
        if corrected:
            self._warn(f"display.{category} 不是布尔值（{value!r}），已按启用处理")
        return enabled

    def get_color_mode(self) -> str:
        """返回颜色模式: 'auto' / 'always' / 'never'"""
        value = self._config.get("output", {}).get("color", "auto")
        mode, corrected = coerce_choice(value, COLOR_MODES, "auto")
        if corrected:
            self._warn(f"output.color 不是 {COLOR_MODES} 之一（{value!r}），已按 auto 处理")
        return mode

    def get_unicode_mode(self) -> str:
        """返回 Unicode 模式: 'auto' / 'always' / 'never'"""
        value = self._config.get("output", {}).get("unicode", "auto")
        mode, corrected = coerce_choice(value, COLOR_MODES, "auto")
        if corrected:
            self._warn(f"output.unicode 不是 {COLOR_MODES} 之一（{value!r}），已按 auto 处理")
        return mode

    def get_timeout(self) -> int:
        """返回采集超时秒数（夹到 ``TIMEOUT_RANGE``；非法值回默认 10）。

        以前直接返回 YAML 原值：``timeout: abc`` 会让 ``TIMEOUT + GRACE`` 抛 TypeError，
        ``timeout: 0`` / 负数会让整批立刻被判超时（第三轮审查实测）。
        """
        value = self._config.get("collect", {}).get("timeout", 10)
        timeout, corrected = coerce_int(value, 10, *TIMEOUT_RANGE)
        if corrected:
            self._warn(
                f"collect.timeout 非法或越界（{value!r}），已按 {timeout} 秒处理"
                f"（合法范围 {TIMEOUT_RANGE[0]}~{TIMEOUT_RANGE[1]}）"
            )
        return timeout

    def is_parallel(self) -> bool:
        """是否并行采集（严格布尔；``parallel: "false"`` 以前是 truthy，关不掉）。"""
        value = self._config.get("collect", {}).get("parallel", True)
        parallel, corrected = coerce_bool(value, True)
        if corrected:
            self._warn(f"collect.parallel 不是布尔值（{value!r}），已按并行处理")
        return parallel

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
        """需要开启的 LHM 硬件组（静态信息用）"""
        groups = self._lhm().get("groups")
        if not isinstance(groups, list) or not groups:
            return ["cpu", "motherboard", "memory", "gpu", "storage"]
        return [str(g) for g in groups]

    def lhm_sensor_groups(self) -> list[str]:
        """传感器采集只开这些组。

        本机实测（管理员）：cpu 458ms / motherboard 147ms / gpu 171ms /
        storage 133ms / memory **2332ms**（DIMM SPD）。默认只开 gpu，
        其余按需加载，避免把每次采集拖慢两三秒。
        """
        groups = self._lhm().get("sensor_groups")
        if isinstance(groups, list) and groups:
            return [str(g) for g in groups]
        return ["gpu"]

    def lhm_memory_spd(self) -> bool:
        """是否读取 DIMM SPD（温度/时序）。实测单次初始化约 2.3 秒。"""
        return bool(self._lhm().get("memory_spd", False))

    def lhm_open_timeout(self) -> int:
        """首次打开 Computer 的软超时提示阈值（秒）"""
        try:
            return int(self._lhm().get("open_timeout", 15))
        except (TypeError, ValueError):
            return 15

    def fan_mapping(self) -> dict:
        """CPU 风扇的配置覆盖（可选）。

        LHM 给风扇的命名是 SuperIO 通道号（``Fan #2``），名字里没有「哪一路是
        CPU」。默认靠运行时波动差异判定（见 ``utils/lhm/fan_pick.py``）；
        已知主板时可以用这里钉死：

            fan_mapping:
              board: "H510M LIGHTXY"
              cpu: "Fan #2"

        注意：``Settings()`` 每次实例化都会**重新读一遍 YAML**（没有缓存），
        所以调用方要复用同一个实例，别在热路径上反复 new。
        """
        section = self._config.get("fan_mapping")
        if not isinstance(section, dict):
            return {}
        board = section.get("board")
        cpu = section.get("cpu")
        mapping = {}
        if isinstance(board, str) and board.strip():
            mapping["board"] = board.strip()
        if isinstance(cpu, str) and cpu.strip():
            mapping["cpu"] = cpu.strip()
        return mapping

    def apply_cli_overrides(self, args) -> None:
        """将命令行参数覆盖到配置中"""
        if getattr(args, "no_color", False):
            self._config.setdefault("output", {})["color"] = "never"
