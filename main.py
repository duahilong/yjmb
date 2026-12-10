"""
HWInfo - Windows 硬件检测工具
主入口：无参数 → GUI，有参数 → CLI
"""
import sys
import os

# 将项目根目录加入 sys.path，确保模块导入正常
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def main():
    # 启动诊断：仅在 HWINFO_STARTUP_TRACE=1 或存在 debug.cfg(startup_trace=1) 时开启。
    # 用于排查「双击后黑框一闪」这类只在特定权限下复现的问题。
    from utils import startup_trace
    trace_on = startup_trace.start({"argv": sys.argv[1:]})
    if trace_on:
        startup_trace.install_excepthook()

    # 打包自检入口：设置 HWINFO_VERIFY_LHM=1 时只跑 LHM 加载验证后退出。
    # 单文件 GUI 版（console=False）看不到诊断输出，这是验证打包后
    # pythonnet + coreclr 能否加载 LHM 的唯一入口。
    if os.environ.get("HWINFO_VERIFY_LHM") == "1":
        from utils.verify_lhm import run_verify

        exit_code = run_verify()
        startup_trace.stop("verify_lhm 结束")
        sys.exit(exit_code)

    # 首先处理编码问题
    startup_trace.mark("IMPORT", "开始导入 format_utils")
    from utils.format_utils import force_utf8_stdout
    force_utf8_stdout()

    # 初始化日志（CLI --debug 时输出 DEBUG 级）
    startup_trace.mark("IMPORT", "开始导入 logger")
    from utils.logger import setup_logging
    setup_logging(debug="--debug" in sys.argv)

    if len(sys.argv) > 1:
        startup_trace.mark("DISPATCH", "CLI 模式")
        from cli.app import run_cli
        try:
            run_cli(sys.argv[1:])
        finally:
            startup_trace.stop("CLI 结束")
    else:
        startup_trace.mark("DISPATCH", "GUI 模式")
        from gui.app import run_gui
        try:
            run_gui()
        finally:
            startup_trace.stop("GUI 结束")



if __name__ == "__main__":
    main()
