"""
cli/app.py - CLI 命令行解析与执行
"""
import sys
import time
import argparse
import os

from core.manager import CollectorManager
from core.registry import get_all_collectors
from core.constants import VERSION, ALL_CATEGORIES
from formatters.terminal import TerminalFormatter
from formatters.json_fmt import JsonFormatter
from config.settings import Settings


def build_parser() -> argparse.ArgumentParser:
    """构建命令行参数解析器"""
    parser = argparse.ArgumentParser(
        prog="hwinfo",
        description="HWInfo - Windows 硬件检测工具",
        epilog="示例: python main.py all | python main.py cpu gpu --json",
    )

    # 位置参数：要显示的类别
    parser.add_argument(
        "categories",
        nargs="*",
        default=["all"],
        help="要显示的硬件类别 (cpu/gpu/memory/storage/network/audio/os/motherboard/all)",
    )

    # 可选参数
    parser.add_argument("--hide", type=str, default="",
                        help="要隐藏的类别，逗号分隔")
    parser.add_argument("--json", action="store_true",
                        help="以 JSON 格式输出")
    parser.add_argument("--brief", action="store_true",
                        help="简洁模式，只显示关键字段")
    parser.add_argument("--no-color", action="store_true",
                        help="禁用彩色输出")
    parser.add_argument("--debug", action="store_true",
                        help="输出调试信息到 stderr")
    parser.add_argument("--config", type=str, default=None,
                        help="指定配置文件路径")
    parser.add_argument("--version", action="version",
                        version=f"HWInfo v{VERSION}")

    return parser


def resolve_categories(
    categories: list[str],
    hide: str,
    settings: Settings | None = None,
) -> list[str] | None:
    """
    解析要采集的类别列表。

    Returns:
        类别列表；None 表示全部。
        空列表表示指定类别全部无效/被隐藏（调用方应报错退出），
        避免静默回退成全量采集的意外行为。
    """
    # 处理 hide
    exclude = set()
    if hide:
        exclude = {h.strip().lower() for h in hide.split(",") if h.strip()}

    # 从配置文件读取禁用的类别
    if settings:
        for cat in ALL_CATEGORIES:
            if not settings.is_display_enabled(cat):
                exclude.add(cat)

    # 处理 categories
    if not categories or "all" in categories:
        # 全部类别，减去 exclude
        if exclude:
            return [c for c in ALL_CATEGORIES if c not in exclude]
        return None  # None 表示全部
    else:
        # 指定类别：过滤无效项与被隐藏项，保留空结果交由调用方处理
        result = []
        for cat in categories:
            cat = cat.strip().lower()
            if cat in ALL_CATEGORIES and cat not in exclude:
                result.append(cat)
        return result


def run_cli(argv: list[str]) -> None:
    """CLI 模式主入口"""
    parser = build_parser()
    args = parser.parse_args(argv)

    # 加载配置
    settings = Settings(config_path=args.config)
    if args.config and settings.explicit_config_error:
        # 显式指定的配置不可用：静默回退默认会让「换一套配置做对比」得出错误结论
        print(f"错误：{settings.explicit_config_error}", file=sys.stderr)
        sys.exit(2)
    for problem in settings.warnings:
        print(f"警告：{problem}", file=sys.stderr)
    settings.apply_cli_overrides(args)

    # 调试模式
    if args.debug:
        print(f"[DEBUG] 参数: {args}", file=sys.stderr)
        print(f"[DEBUG] 配置: color={settings.get_color_mode()}, "
              f"unicode={settings.get_unicode_mode()}, "
              f"timeout={settings.get_timeout()}s, "
              f"parallel={settings.is_parallel()}", file=sys.stderr)

    # 确定要采集的类别
    categories = resolve_categories(args.categories, args.hide, settings)

    if categories == []:
        # 指定的类别全部无效或被隐藏/排除，静默全量采集是意外行为
        print("错误：指定的类别均无效或已被隐藏，未采集任何内容", file=sys.stderr)
        sys.exit(2)

    if args.debug:
        print(f"[DEBUG] 采集类别: {categories or '全部'}", file=sys.stderr)

    # 传感器驱动（CPU 温度/风扇/DIMM）需要 PawnIO；内嵌安装器会静默装上。
    # CLI 版普通权限，装不上就跳过，温度类字段照样输出（值为空）。
    try:
        from utils.lhm import driver_install

        status = driver_install.ensure_installed()
        if args.debug:
            print(f"[DEBUG] PawnIO 驱动: {status}", file=sys.stderr)
    except Exception:
        pass

    # 加载所有 collector 模块（触发注册）
    import collectors
    collectors.load_all()

    # 创建 manager 并注册所有 collector
    manager = CollectorManager()
    manager.TIMEOUT = settings.get_timeout()
    for c in get_all_collectors():
        manager.register(c)

    if args.debug:
        print(f"[DEBUG] 已注册: {[c['name'] for c in manager.list_collectors()]}", file=sys.stderr)

    # 执行采集
    start_time = time.perf_counter()
    result = manager.collect(
        categories=categories,
        parallel=settings.is_parallel(),
        settings=settings,
    )
    total_time = time.perf_counter() - start_time

    if args.debug:
        print(f"[DEBUG] 采集耗时: {result.elapsed_seconds}s (总耗时: {total_time:.2f}s)", file=sys.stderr)
        print(f"[DEBUG] 采集结果: {list(result.data.keys())}", file=sys.stderr)
        if result.timings:
            print(f"[DEBUG] 各模块耗时:", file=sys.stderr)
            for name, elapsed in sorted(result.timings.items(), key=lambda x: -x[1]):
                print(f"[DEBUG]   {name}: {elapsed:.3f}s", file=sys.stderr)
    if args.debug:
        lhm = getattr(result, "lhm", None) or {}
        if not lhm:
            print("[DEBUG] LHM: 未采集（配置关闭或未初始化）", file=sys.stderr)
        elif not lhm.get("runtime_available"):
            print(f"[DEBUG] LHM: 运行时不可用 - {lhm.get('runtime_error')}", file=sys.stderr)
            print(f"[DEBUG] LHM DLL 目录: {lhm.get('dll_dir')}", file=sys.stderr)
        elif not lhm.get("session_open"):
            print(f"[DEBUG] LHM: 会话未开启 - {lhm.get('session_error')}", file=sys.stderr)
        else:
            print(
                f"[DEBUG] LHM: 可用 admin={lhm.get('is_admin')} "
                f"open={lhm.get('open_ms')}ms update={lhm.get('update_ms')}ms "
                f"传感器采集={lhm.get('sensors_enabled')} "
                f"节点={lhm.get('nodes')} 传感器={lhm.get('sensors')}",
                file=sys.stderr,
            )
        if result.errors:
            print(f"[DEBUG] 错误: {result.errors}", file=sys.stderr)
        if result.warnings:
            print(f"[DEBUG] 警告: {result.warnings}", file=sys.stderr)

    # 选择 formatter 并输出
    if args.json:
        formatter = JsonFormatter()
    else:
        # 根据配置决定颜色/unicode
        use_color = not args.no_color and settings.get_color_mode() != "never"
        use_unicode = settings.get_unicode_mode() != "never"
        formatter = TerminalFormatter(
            use_color=use_color,
            use_unicode=use_unicode,
        )

    output = formatter.render(result, brief=args.brief)
    print(output)

    # 非管理员提示（仅终端模式，JSON 输出不污染数据）
    if not args.json:
        from utils.format_utils import is_admin
        if not is_admin():
            print("提示：以管理员运行可获取更完整的磁盘健康信息")

    # 自动化调用需要非零退出码表示采集失败；输出仍保持完整。
    if result.errors:
        sys.exit(1)
