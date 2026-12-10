"""实测总览卡片在不同窗口宽度下的尺寸，判断是否真的"固定宽度"。"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, r"D:\Code-Project\jkmb")

from PySide6.QtWidgets import QApplication

from core.manager import CollectResult
from gui import theme
from gui.app import application_font, install_system_fonts
from gui.main_window import MainWindow
from tests.conftest import sample_cpu_data, sample_full_data, sample_storage_data


def demo_result():
    cpu = sample_cpu_data.__wrapped__()
    storage = sample_storage_data.__wrapped__()
    data = sample_full_data.__wrapped__(cpu, storage)
    return CollectResult(data=data, errors=[], warnings=[], elapsed_seconds=1.0)


def main():
    app = QApplication([])
    install_system_fonts()
    app.setFont(application_font())
    app.setStyle("Fusion")
    app.setStyleSheet(theme.build_qss())

    window = MainWindow(auto_collect=False)
    result = demo_result()
    window._result = result
    window.overview.set_result(result)
    window.show()

    for width in (1100, 1440, 1800, 2400):
        window.resize(width, 900)
        app.processEvents()
        window.overview.set_result(result)
        app.processEvents()
        cards = window.overview._metric_cards
        cpu_card = cards["cpu"]
        chart = cpu_card.chart
        print(
            f"window={width:5} | 内容宽={window.overview.width():5} "
            f"| CPU 卡={cpu_card.width():4}x{cpu_card.height():3} "
            f"| 曲线={chart.width():4}x{chart.height():3} "
            f"| 内存卡={cards['memory'].width():4}"
        )

    window.close()


if __name__ == "__main__":
    main()
