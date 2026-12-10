"""渲染总览页 CPU 卡片：注入模拟实时数据，输出浅色截图。

用法：
    python prototypes/windows11/capture_live_cpu.py

注：深色主题在离屏渲染里切换不稳定（见 0.2.8 记录），这里只出浅色。
卡片颜色全部取自 theme.P，切换主题时会自动跟随，不需要单独截图。
"""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
ROOT = Path(r"D:\Code-Project\jkmb")
sys.path.insert(0, str(ROOT))

from PySide6.QtWidgets import QApplication

from core.manager import CollectResult
from gui import theme
from gui.app import application_font, install_system_fonts
from tests.conftest import sample_cpu_data, sample_full_data, sample_storage_data

OUT = ROOT / "prototypes" / "windows11" / "out"
MEM_WAVE = [39, 40, 41, 41, 42, 43, 44, 43, 42, 41, 40, 39,
            38, 39, 40, 41, 42, 43, 44, 45, 44, 43, 42, 41]

WAVE = [12, 18, 26, 41, 63, 78, 91, 74, 55, 38, 29, 24, 22, 31, 47, 66,
        82, 88, 67, 49, 35, 27, 21, 17, 15, 19, 28, 44, 58, 71, 83, 76,
        61, 45, 33, 26, 23, 20, 24, 34, 52, 68, 79, 72, 57, 41, 30, 25]


def demo_result() -> CollectResult:
    cpu = sample_cpu_data.__wrapped__()
    storage = sample_storage_data.__wrapped__()
    data = sample_full_data.__wrapped__(cpu, storage)
    return CollectResult(data=data, errors=[], warnings=[], elapsed_seconds=2.09)


def render(app, dark: bool, name: str) -> None:
    """主题由 prefs 决定，而 MainWindow 构造时（以及 apply_appearance 里）
    都会重新读 prefs 覆盖当前主题。所以这里临时替换 prefs.gui_prefs。
    """
    from gui import prefs
    from gui.main_window import MainWindow

    original = prefs.gui_prefs
    prefs.gui_prefs = lambda: {**original(), "theme": "dark" if dark else "light"}
    try:
        window = MainWindow(auto_collect=False)
        # 与 capture_real_gui.py 一致：改 prefs 后必须重刷外观才会真正换主题
        window.apply_appearance(rebuild=True)
    finally:
        prefs.gui_prefs = original

    app.processEvents()
    print("theme =", theme.current_name() if hasattr(theme, "current_name") else "?")

    result = demo_result()
    window._result = result
    window.overview.set_result(result)
    window.detail.set_result(result)
    window.resize(1440, 900)
    window.show()
    app.processEvents()

    for index, value in enumerate(WAVE):
        window.overview._on_live_cpu({
            "load": value, "temp": 46, "fan": 1327, "power": 38.5,
            "memory_load": MEM_WAVE[index % len(MEM_WAVE)],
            "memory_temps": [{"name": "DIMM #0", "value": 30.5},
                              {"name": "DIMM #2", "value": 29.3}],
        })
    app.processEvents()

    window.grab().save(str(OUT / name))
    print("saved", name)

    # 窄窗口：验证指标卡与面板自动换行，不再挤压文字
    narrow = name.replace(".png", "-narrow.png")
    window.resize(980, 900)
    app.processEvents()
    window.overview.set_result(result)
    for index, value in enumerate(WAVE):
        window.overview._on_live_cpu({
            "load": value, "temp": 46, "fan": 1327, "power": 38.5,
            "memory_load": MEM_WAVE[index % len(MEM_WAVE)],
            "memory_temps": [{"name": "DIMM #0", "value": 30.5},
                              {"name": "DIMM #2", "value": 29.3}],
        })
    app.processEvents()
    window.grab().save(str(OUT / narrow))
    print("saved", narrow)

    window.close()
    app.processEvents()


def main():
    only = sys.argv[1] if len(sys.argv) > 1 else ""
    app = QApplication([])
    install_system_fonts()
    app.setFont(application_font())
    app.setStyle("Fusion")

    if only in ("", "light"):
        render(app, False, "15-cpu-live-light.png")


if __name__ == "__main__":
    try:
        main()
    finally:
        try:
            from gui import live_cpu

            live_cpu.stop_live_cpu()
        except Exception:
            pass
