"""Windows 11 / Fluent 2 inspired theme tokens and QSS for HWInfo."""
from __future__ import annotations


LIGHT = {
    "bg": "#F3F3F3",
    "layer": "#FFFFFF",
    "card": "#FFFFFF",
    "card_alt": "#FAFAFA",
    "ink": "#1B1B1B",
    "text": "#1B1B1B",
    "text2": "#5D5D5D",
    "muted": "#5D5D5D",
    "faint": "#7A7A7A",
    "tertiary": "#7A7A7A",
    "line": "#E1E1E1",
    "line_soft": "#EFEFEF",
    "field": "#F5F5F5",
    "hover": "#EAEAEA",
    "accent": "#0067C0",
    "accent_soft": "#EAF3FC",
    "ok": "#0F7B0F",
    "ok_bg": "#E8F5E9",
    "warn": "#9D5D00",
    "warn_bg": "#FFF4CE",
    "err": "#C42B1C",
    "err_bg": "#FDE7E9",
    "off": "#7A7A7A",
    "on_accent": "#FFFFFF",
    "shadow": "#000000",
    "nav_bg": "#F3F3F3",
    "titlebar": "#F3F3F3",
}

DARK = {
    "bg": "#202020",
    "layer": "#2B2B2B",
    "card": "#2D2D2D",
    "card_alt": "#323232",
    "ink": "#FFFFFF",
    "text": "#FFFFFF",
    "text2": "#C5C5C5",
    "muted": "#C5C5C5",
    "faint": "#9A9A9A",
    "tertiary": "#9A9A9A",
    "line": "#454545",
    "line_soft": "#3A3A3A",
    "field": "#333333",
    "hover": "#383838",
    "accent": "#60CDFF",
    "accent_soft": "#243B4A",
    "ok": "#6CCB5F",
    "ok_bg": "#233526",
    "warn": "#FCE100",
    "warn_bg": "#3D3820",
    "err": "#FF99A4",
    "err_bg": "#472A31",
    "off": "#9A9A9A",
    "on_accent": "#003B5C",
    "shadow": "#000000",
    "nav_bg": "#202020",
    "titlebar": "#202020",
}

# Active palette. Mutated in place so existing ``from gui.theme import P`` imports stay live.
P = dict(LIGHT)
DENSITY = {"compact": 0.92, "standard": 1.0, "large": 1.10}
DENSITY_LABELS = {"compact": "紧凑", "standard": "标准", "large": "大字"}
THEME_LABELS = {"light": "浅色", "dark": "深色", "system": "跟随系统"}
_state = {"theme": "light", "density": "standard"}


def set_theme(name: str) -> None:
    name = name if name in ("light", "dark") else "light"
    _state["theme"] = name
    P.clear()
    P.update(DARK if name == "dark" else LIGHT)


def get_theme() -> str:
    return _state["theme"]


def set_density(name: str) -> None:
    if name in DENSITY:
        _state["density"] = name


def get_density() -> str:
    return _state["density"]


def sp(value: float) -> int:
    """Spacing/size scale: density, minimum 1px."""
    return max(1, round(value * DENSITY[_state["density"]]))


def build_qss() -> str:
    """Global Fluent-inspired QSS. Pages should prefer object names over inline styles."""
    return f"""
    * {{
        font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
        font-size: {sp(15)}px;
    }}
    QWidget {{ color: {P['text']}; }}
    #root, #contentLayer {{ background-color: {P['layer']}; }}
    /* 详情 / 设置 / 关于页：自己把背景画出来。
       它们的滚动区视口在 Fusion 下会带一份**默认（深色）调色板**，样式表只在
       窗口建好之前应用过一次时不会被重新 polish，背景就变成黑的（0.9.3 之后审查发现）。
       显式给页面 / 滚动区 / 内容区上背景色，不再依赖 polish 时机。 */
    #categoryDetailPage, #settingsPage, #aboutPage,
    #detailScroll, #detailContent,
    #settingsScroll, #settingsContent,
    #aboutScroll, #aboutContent {{
        background-color: {P['layer']};
    }}
    QFrame#card {{
        background-color: {P['card']}; border: 1px solid {P['line']};
        border-radius: {sp(8)}px;
    }}
    QProgressBar {{
        background: {P['line']}; border: none; border-radius: {sp(2)}px;
    }}
    QProgressBar::chunk {{ background: {P['accent']}; border-radius: {sp(2)}px; }}
    #navPane {{ background-color: {P['nav_bg']}; border-right: 1px solid {P['line']}; }}
    #commandBar {{ background-color: {P['layer']}; border-bottom: 1px solid {P['line']}; }}
    #pageTitle {{ font-size: {sp(30)}px; font-weight: 600; color: {P['text']}; }}
    #pageSubtitle {{ font-size: {sp(15)}px; color: {P['text2']}; }}
    #sectionTitle {{ font-size: {sp(18)}px; font-weight: 600; color: {P['text']}; }}
    #cardTitle {{ font-size: {sp(16)}px; font-weight: 600; color: {P['text']}; }}
    #metricLabel {{ font-size: {sp(13)}px; color: {P['text2']}; }}
    #metricValue {{ font-size: {sp(30)}px; font-weight: 600; color: {P['text']}; }}
    #metricSubtitle {{ font-size: {sp(13)}px; color: {P['text2']}; }}
    #deviceName {{ font-size: {sp(14)}px; color: {P['text']}; }}
    #deviceSpec {{ font-size: {sp(13)}px; color: {P['text2']}; }}
    #propertyLabel {{ font-size: {sp(14)}px; color: {P['text2']}; }}
    #propertyValue {{ font-size: {sp(14)}px; color: {P['text']}; }}
    #statusPill {{ font-size: {sp(12)}px; font-weight: 600; }}
    #muted {{ color: {P['text2']}; font-size: {sp(13)}px; }}
    #navVersion {{ color: {P['faint']}; font-size: {sp(12)}px; }}

    QListWidget#navList {{
        background: transparent; border: none; outline: 0; padding: {sp(6)}px;
    }}
    QListWidget#navList::item {{
        padding: {sp(9)}px {sp(12)}px; margin: {sp(2)}px 0;
        border-radius: {sp(4)}px; color: {P['text2']};
    }}
    QListWidget#navList::item:hover {{ background: {P['hover']}; color: {P['text']}; }}
    QListWidget#navList::item:selected {{
        background: {P['accent_soft']}; color: {P['accent']}; font-weight: 600;
    }}

    QLineEdit#searchBox {{
        background: {P['card_alt']}; border: 1px solid {P['line']};
        border-radius: {sp(4)}px; padding: 0 {sp(10)}px;
        min-height: {sp(30)}px; color: {P['text']}; font-size: {sp(14)}px;
        selection-background-color: {P['accent_soft']};
    }}
    QLineEdit#searchBox:focus {{ border: 1px solid {P['accent']}; }}
    QLineEdit#searchBox::placeholder {{ color: {P['faint']}; }}

    QToolButton#commandButton {{
        background: transparent; border: none; border-radius: {sp(4)}px;
        padding: {sp(6)}px {sp(8)}px; color: {P['text']}; font-size: {sp(13)}px;
    }}
    QToolButton#commandButton:hover {{ background: {P['hover']}; }}
    QToolButton#commandButton:pressed {{ background: {P['line']}; }}

    QPushButton#primaryButton {{
        background: {P['accent']}; color: {P['on_accent']}; border: none;
        border-radius: {sp(4)}px; padding: {sp(7)}px {sp(16)}px;
        font-size: {sp(14)}px; font-weight: 600;
    }}
    QPushButton#primaryButton:hover {{ background: {P['accent']}; }}
    QPushButton#secondaryButton {{
        background: {P['card']}; color: {P['text']}; border: 1px solid {P['line']};
        border-radius: {sp(4)}px; padding: {sp(6)}px {sp(14)}px;
        font-size: {sp(14)}px;
    }}
    QPushButton#secondaryButton:hover {{ background: {P['hover']}; }}

    QCheckBox {{ spacing: {sp(8)}px; font-size: {sp(14)}px; }}
    QCheckBox::indicator {{ width: {sp(18)}px; height: {sp(18)}px; }}
    QComboBox, QSpinBox {{
        background: {P['card']}; border: 1px solid {P['line']};
        border-radius: {sp(4)}px; padding: {sp(4)}px {sp(8)}px;
        min-height: {sp(24)}px; color: {P['text']};
    }}

    QScrollArea {{ background: transparent; border: none; }}
    QScrollBar:vertical {{
        background: transparent; width: {sp(10)}px; margin: 0;
    }}
    QScrollBar::handle:vertical {{
        background: {P['faint']};
        border: 3px solid transparent; background-clip: content-box;
        border-radius: {sp(5)}px; min-height: {sp(28)}px;
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar:horizontal {{ height: 0; }}

    QToolTip {{
        background: {P['text']}; color: {P['layer']}; border: none;
        padding: {sp(5)}px {sp(8)}px; border-radius: {sp(4)}px;
        font-size: {sp(12)}px;
    }}
    """
