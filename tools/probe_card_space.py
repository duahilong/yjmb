"""量化指标卡内部的实际空间分配，判断"多一行文字"到底有没有位置。"""
import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, r"D:\Code-Project\jkmb")

from PySide6.QtWidgets import QApplication

from gui import theme
from gui.app import application_font, install_system_fonts
from gui.components import MetricCard

app = QApplication([])
install_system_fonts()
app.setFont(application_font())
app.setStyle("Fusion")
app.setStyleSheet(theme.build_qss())

for width in (231, 291, 531):
    card = MetricCard("cpu", "处理器", "25%", "46 °C · 1327 RPM · 38 W",
                      chart=True, meta_in_header=True)
    card.resize(width, 152)
    card.show()
    app.processEvents()

    lay = card.layout()
    parts = []
    for index in range(lay.count()):
        item = lay.itemAt(index)
        widget = item.widget()
        if widget is not None:
            parts.append(f"{type(widget).__name__}={widget.height()}")
        else:
            sub = item.layout()
            parts.append(f"hbox={sub.geometry().height() if sub else '?'}")
    print(f"卡宽={width} 卡高={card.height()} 边距={lay.contentsMargins().top()}/"
          f"{lay.contentsMargins().bottom()} 间距={lay.spacing()}")
    print("   ", " ".join(parts))
    print(f"    曲线 min={card.chart.minimumHeight()} 实际={card.chart.height()} "
          f"值高={card.value_label.height()} 标签高={card.subtitle_label.height()}")
    card.close()
