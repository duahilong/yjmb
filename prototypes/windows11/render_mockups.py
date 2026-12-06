"""Render high-fidelity Windows 11 / Fluent 2 HWInfo mockups.

Static design exploration only. Does not import or modify the formal GUI.
Run from the project root:
    python prototypes/windows11/render_mockups.py
"""
from __future__ import annotations

import math
from pathlib import Path
from typing import Iterable

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "prototypes" / "windows11" / "out"
OUT.mkdir(parents=True, exist_ok=True)

S = 2  # supersampling for smooth static mockups
FONT_SCALE = 1.0
FONT_DIR = Path("C:/Windows/Fonts")
FONT_REGULAR = FONT_DIR / "segoeui.ttf"
FONT_BOLD = FONT_DIR / "segoeuib.ttf"
FONT_CJK = FONT_DIR / "msyh.ttc"
FONT_CJK_BOLD = FONT_DIR / "msyhbd.ttc"
FONT_MONO = FONT_DIR / "consola.ttf"
FONT_MONO_BOLD = FONT_DIR / "consolab.ttf"
APP_ICON = Image.open(ROOT / "assets" / "hwinfo.ico").convert("RGBA")

LIGHT = {
    "desktop": "#DDE3EA",
    "bg": "#F3F3F3",
    "layer": "#FFFFFF",
    "card": "#FFFFFF",
    "card_alt": "#FAFAFA",
    "text": "#1B1B1B",
    "text2": "#5D5D5D",
    "text3": "#7A7A7A",
    "stroke": "#E1E1E1",
    "stroke_strong": "#C9C9C9",
    "hover": "#EAEAEA",
    "accent": "#0067C0",
    "accent_bg": "#EAF3FC",
    "success": "#0F7B0F",
    "success_bg": "#E8F5E9",
    "warning": "#9D5D00",
    "warning_bg": "#FFF4CE",
    "error": "#C42B1C",
    "error_bg": "#FDE7E9",
    "titlebar": "#F3F3F3",
    "shadow": "#00000018",
}

DARK = {
    "desktop": "#11161D",
    "bg": "#202020",
    "layer": "#2B2B2B",
    "card": "#2D2D2D",
    "card_alt": "#323232",
    "text": "#FFFFFF",
    "text2": "#C5C5C5",
    "text3": "#9A9A9A",
    "stroke": "#454545",
    "stroke_strong": "#5A5A5A",
    "hover": "#383838",
    "accent": "#60CDFF",
    "accent_bg": "#243B4A",
    "success": "#6CCB5F",
    "success_bg": "#233526",
    "warning": "#FCE100",
    "warning_bg": "#3D3820",
    "error": "#FF99A4",
    "error_bg": "#472A31",
    "titlebar": "#202020",
    "shadow": "#00000066",
}

NAV_ITEMS = [
    ("overview", "总览"),
    ("os", "操作系统"),
    ("motherboard", "主板"),
    ("cpu", "处理器"),
    ("memory", "内存"),
    ("gpu", "显卡"),
    ("storage", "存储"),
    ("network", "网络"),
    ("audio", "音频"),
    ("monitor", "显示器"),
]

_font_cache: dict[tuple[str, int, bool, bool], ImageFont.FreeTypeFont] = {}


def px(v: float) -> int:
    return int(round(v * S))


def rgb(value: str) -> tuple[int, int, int]:
    value = value.lstrip("#")
    return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))


def rgba(value: str, alpha: int = 255) -> tuple[int, int, int, int]:
    return (*rgb(value), alpha)


def has_cjk(text: str) -> bool:
    return any(ord(ch) >= 0x2E80 for ch in text)


def get_font(size: float, bold: bool = False, mono: bool = False, cjk: bool | None = None):
    if cjk is None:
        cjk = False
    key = (str(size), int(bold), int(mono), int(cjk), FONT_SCALE)
    if key in _font_cache:
        return _font_cache[key]
    if mono:
        path = FONT_MONO_BOLD if bold else FONT_MONO
    elif cjk:
        path = FONT_CJK_BOLD if bold else FONT_CJK
    else:
        path = FONT_BOLD if bold else FONT_REGULAR
    font = ImageFont.truetype(str(path), px(size * FONT_SCALE))
    _font_cache[key] = font
    return font


def text(draw: ImageDraw.ImageDraw, xy, value: str, size: float = 14,
         fill: str = "#1B1B1B", bold: bool = False, mono: bool = False,
         anchor: str = "lt", cjk: bool | None = None):
    if cjk is None:
        cjk = has_cjk(value)
    font = get_font(size, bold=bold, mono=mono, cjk=cjk)
    draw.text((px(xy[0]), px(xy[1])), str(value), font=font, fill=fill, anchor=anchor)


def text_width(draw: ImageDraw.ImageDraw, value: str, size: float = 14,
               bold: bool = False, mono: bool = False) -> float:
    font = get_font(size, bold=bold, mono=mono, cjk=has_cjk(value))
    return draw.textlength(str(value), font=font) / S


def rounded(draw: ImageDraw.ImageDraw, box, radius: float, fill: str | None = None,
            outline: str | None = None, width: float = 1):
    draw.rounded_rectangle(
        tuple(px(v) for v in box), radius=px(radius), fill=fill, outline=outline,
        width=max(1, px(width)),
    )


def line(draw: ImageDraw.ImageDraw, points: Iterable[tuple[float, float]], fill: str,
         width: float = 1):
    draw.line([(px(x), px(y)) for x, y in points], fill=fill, width=max(1, px(width)), joint="curve")


def circle(draw: ImageDraw.ImageDraw, box, fill: str | None = None, outline: str | None = None,
           width: float = 1):
    draw.ellipse(tuple(px(v) for v in box), fill=fill, outline=outline, width=max(1, px(width)))


def draw_icon(draw: ImageDraw.ImageDraw, name: str, x: float, y: float,
              size: float = 20, color: str = "#5D5D5D"):
    """Small Fluent-like line icon set, drawn on a 24x24 grid."""
    k = size / 24.0

    def p(a, b):
        return (x + a * k, y + b * k)

    def box(a, b, c, d):
        return (x + a * k, y + b * k, x + c * k, y + d * k)

    w = max(1.0, 1.6 * k)
    if name == "overview":
        for a, b in ((3, 3), (14, 3), (3, 14), (14, 14)):
            rounded(draw, box(a, b, a + 7, b + 7), 1.2 * k, outline=color, width=w)
    elif name == "os":
        for a, b in ((3, 4), (13.5, 4), (3, 13.5), (13.5, 13.5)):
            draw.rectangle(box(a, b, a + 7.5, b + 6.5), outline=color, width=px(w))
    elif name == "motherboard":
        rounded(draw, box(4, 4, 20, 20), 1.5 * k, outline=color, width=w)
        rounded(draw, box(8, 8, 16, 16), 1.0 * k, outline=color, width=w)
        for a in (7, 10, 13, 16):
            line(draw, [p(a, 2), p(a, 4)], color, w)
            line(draw, [p(a, 20), p(a, 22)], color, w)
        for b in (7, 10, 13, 16):
            line(draw, [p(2, b), p(4, b)], color, w)
            line(draw, [p(20, b), p(22, b)], color, w)
    elif name == "cpu":
        rounded(draw, box(6, 6, 18, 18), 1.5 * k, outline=color, width=w)
        rounded(draw, box(9, 9, 15, 15), 1.0 * k, outline=color, width=w)
        for a in (8, 11, 14, 17):
            line(draw, [p(a, 3), p(a, 6)], color, w)
            line(draw, [p(a, 18), p(a, 21)], color, w)
        for b in (8, 11, 14, 17):
            line(draw, [p(3, b), p(6, b)], color, w)
            line(draw, [p(18, b), p(21, b)], color, w)
    elif name == "memory":
        rounded(draw, box(2, 6, 22, 18), 1.5 * k, outline=color, width=w)
        for a in (5, 9, 13, 17):
            rounded(draw, box(a, 9, a + 3, 15), 0.6 * k, outline=color, width=w)
        for a in (5, 9, 13, 17):
            line(draw, [p(a, 18), p(a, 20)], color, w)
    elif name == "gpu":
        rounded(draw, box(2, 6, 22, 19), 1.5 * k, outline=color, width=w)
        circle(draw, box(5, 9, 11, 15), outline=color, width=w)
        circle(draw, box(13, 9, 19, 15), outline=color, width=w)
        line(draw, [p(4, 19), p(4, 22)], color, w)
        line(draw, [p(20, 19), p(20, 22)], color, w)
    elif name == "storage":
        rounded(draw, box(3, 4, 21, 20), 2.0 * k, outline=color, width=w)
        circle(draw, box(8, 8, 16, 16), outline=color, width=w)
        circle(draw, box(11, 11, 13, 13), fill=color)
        line(draw, [p(5, 20), p(8, 20)], color, w)
    elif name == "network":
        circle(draw, box(3, 4, 9, 10), outline=color, width=w)
        circle(draw, box(15, 4, 21, 10), outline=color, width=w)
        circle(draw, box(9, 15, 15, 21), outline=color, width=w)
        line(draw, [p(7, 9), p(11, 16)], color, w)
        line(draw, [p(17, 9), p(13, 16)], color, w)
    elif name == "audio":
        draw.polygon([p(3, 9), p(7, 9), p(12, 5), p(12, 19), p(7, 15), p(3, 15)], outline=color)
        line(draw, [p(3, 9), p(3, 15)], color, w)
        line(draw, [p(7, 9), p(7, 15)], color, w)
        draw.arc(box(14, 7, 22, 17), -55, 55, fill=color, width=px(w))
        draw.arc(box(16, 4, 25, 20), -55, 55, fill=color, width=px(w))
    elif name == "monitor":
        rounded(draw, box(2, 3, 22, 16), 1.5 * k, outline=color, width=w)
        line(draw, [p(12, 16), p(12, 21)], color, w)
        line(draw, [p(7, 21), p(17, 21)], color, w)
    elif name == "settings":
        circle(draw, box(7, 7, 17, 17), outline=color, width=w)
        circle(draw, box(10, 10, 14, 14), outline=color, width=w)
        for a in range(0, 360, 45):
            r = math.radians(a)
            line(draw, [p(12 + 6 * math.cos(r), 12 + 6 * math.sin(r)),
                        p(12 + 9 * math.cos(r), 12 + 9 * math.sin(r))], color, w)
    elif name == "about":
        circle(draw, box(3, 3, 21, 21), outline=color, width=w)
        circle(draw, box(11, 10, 13, 12), fill=color)
        line(draw, [p(12, 14), p(12, 18)], color, w)
    elif name == "refresh":
        draw.arc(box(4, 4, 20, 20), 35, 320, fill=color, width=px(w))
        draw.polygon([p(18, 3), p(22, 8), p(16, 8)], fill=color)
    elif name == "export":
        line(draw, [p(12, 3), p(12, 15)], color, w)
        line(draw, [p(7, 8), p(12, 3), p(17, 8)], color, w)
        line(draw, [p(4, 14), p(4, 21), p(20, 21), p(20, 14)], color, w)
    elif name == "copy":
        rounded(draw, box(8, 3, 21, 16), 1.5 * k, outline=color, width=w)
        rounded(draw, box(3, 8, 16, 21), 1.5 * k, outline=color, width=w)
    elif name == "search":
        circle(draw, box(3, 3, 15, 15), outline=color, width=w)
        line(draw, [p(14, 14), p(21, 21)], color, w)
    elif name == "more":
        for a in (5, 12, 19):
            circle(draw, box(a - 1.5, 10.5, a + 1.5, 13.5), fill=color)
    elif name == "back":
        line(draw, [p(21, 12), p(3, 12)], color, w)
        line(draw, [p(9, 5), p(3, 12), p(9, 19)], color, w)
    elif name == "chevron":
        line(draw, [p(9, 5), p(16, 12), p(9, 19)], color, w)
    elif name == "check":
        line(draw, [p(4, 12), p(9, 17), p(20, 6)], color, w)
    elif name == "warning":
        draw.polygon([p(12, 3), p(22, 20), p(2, 20)], outline=color)
        line(draw, [p(12, 9), p(12, 14)], color, w)
        circle(draw, box(11.2, 16.5, 12.8, 18.1), fill=color)
    elif name == "menu":
        for b in (6, 12, 18):
            line(draw, [p(4, b), p(20, b)], color, w)


def draw_app_icon(image: Image.Image, x: float, y: float, size: float = 16):
    icon = APP_ICON.resize((px(size), px(size)), Image.Resampling.LANCZOS)
    image.alpha_composite(icon, (px(x), px(y)))


def draw_pill(draw: ImageDraw.ImageDraw, x: float, y: float, label: str,
              theme: dict, kind: str = "success", size: float = 12) -> float:
    fg = theme[kind]
    bg = theme[f"{kind}_bg"]
    w = text_width(draw, label, size=size, bold=True) + 20
    rounded(draw, (x, y, x + w, y + 24), 4, fill=bg)
    text(draw, (x + 10, y + 5), label, size=size, fill=fg, bold=True)
    return w


def draw_toggle(draw: ImageDraw.ImageDraw, x: float, y: float, on: bool, theme: dict):
    bg = theme["accent"] if on else theme["stroke_strong"]
    rounded(draw, (x, y, x + 40, y + 20), 10, fill=bg)
    cx = x + 30 if on else x + 10
    circle(draw, (cx - 7, y + 3, cx + 7, y + 17), fill="#FFFFFF")


def draw_progress(draw: ImageDraw.ImageDraw, x: float, y: float, w: float,
                  value: float, theme: dict, height: float = 4):
    rounded(draw, (x, y, x + w, y + height), height / 2, fill=theme["stroke"])
    rounded(draw, (x, y, x + max(height, w * value), y + height), height / 2, fill=theme["accent"])


def draw_card(draw: ImageDraw.ImageDraw, box, theme: dict, radius: float = 8):
    x1, y1, x2, y2 = box
    rounded(draw, (x1, y1 + 2, x2, y2 + 2), radius, fill=theme["shadow"])
    rounded(draw, box, radius, fill=theme["card"], outline=theme["stroke"], width=1)


def draw_window_base(width: int, height: int, theme: dict, title: str = "HWInfo",
                     compact: bool = False) -> tuple[Image.Image, ImageDraw.ImageDraw, dict]:
    image = Image.new("RGBA", (px(width), px(height)), theme["desktop"])
    draw = ImageDraw.Draw(image)

    # Soft desktop/window shadow.
    shadow = Image.new("RGBA", image.size, (0, 0, 0, 0))
    sd = ImageDraw.Draw(shadow)
    sd.rounded_rectangle((px(20), px(28), px(width - 20), px(height - 16)),
                         radius=px(10), fill=(0, 0, 0, 70))
    shadow = shadow.filter(ImageFilter.GaussianBlur(px(12)))
    image.alpha_composite(shadow)
    draw = ImageDraw.Draw(image)

    win = (24, 24, width - 24, height - 24)
    rounded(draw, win, 8, fill=theme["layer"], outline=theme["stroke_strong"], width=1)

    # Native-looking title bar.
    rounded(draw, (24, 24, width - 24, 72), 8, fill=theme["titlebar"])
    draw.rectangle((px(24), px(56), px(width - 24), px(72)), fill=theme["titlebar"])
    draw_app_icon(image, 40, 40, 16)
    text(draw, (64, 40), title, size=13, fill=theme["text"])
    line(draw, [(24, 72), (width - 24, 72)], theme["stroke"], 1)

    # Caption buttons.
    cap_y = 24
    for i, kind in enumerate(("min", "max", "close")):
        x = width - 24 - (3 - i) * 46
        if kind == "min":
            line(draw, [(x + 15, cap_y + 25), (x + 31, cap_y + 25)], theme["text"], 1)
        elif kind == "max":
            draw.rectangle((px(x + 15), px(cap_y + 18), px(x + 31), px(cap_y + 32)),
                           outline=theme["text"], width=px(1))
        else:
            line(draw, [(x + 16, cap_y + 18), (x + 30, cap_y + 32)], theme["text"], 1)
            line(draw, [(x + 30, cap_y + 18), (x + 16, cap_y + 32)], theme["text"], 1)

    nav_w = 56 if compact else 240
    draw.rectangle((px(24), px(72), px(24 + nav_w), px(height - 24)), fill=theme["bg"])
    line(draw, [(24 + nav_w, 72), (24 + nav_w, height - 24)], theme["stroke"], 1)

    # Command bar.
    draw.rectangle((px(24 + nav_w), px(72), px(width - 24), px(120)), fill=theme["layer"])
    line(draw, [(24 + nav_w, 120), (width - 24, 120)], theme["stroke"], 1)

    layout = {
        "win": win,
        "nav_x": 24,
        "nav_w": nav_w,
        "content_x": 24 + nav_w,
        "content_w": width - 24 - (24 + nav_w),
        "command_y": 72,
        "content_y": 120,
        "bottom": height - 24,
        "compact": compact,
    }
    return image, draw, layout


def draw_nav(draw: ImageDraw.ImageDraw, layout: dict, theme: dict, selected: str = "overview"):
    x = layout["nav_x"]
    w = layout["nav_w"]
    compact = layout["compact"]
    start_y = 92
    row_h = 40
    for i, (key, label) in enumerate(NAV_ITEMS):
        y = start_y + i * row_h
        if key == selected:
            if compact:
                rounded(draw, (x + 8, y, x + w - 8, y + 36), 4, fill=theme["accent_bg"])
            else:
                rounded(draw, (x + 4, y, x + w - 4, y + 36), 4, fill=theme["accent_bg"])
                draw.rectangle((px(x + 4), px(y + 8), px(x + 7), px(y + 28)), fill=theme["accent"])
        color = theme["accent"] if key == selected else theme["text2"]
        if compact:
            draw_icon(draw, key, x + (w - 20) / 2, y + 8, 20, color)
        else:
            draw_icon(draw, key, x + 16, y + 8, 20, color)
            text(draw, (x + 48, y + 9), label, size=14, fill=theme["text"] if key == selected else theme["text2"],
                 bold=key == selected)

    footer_y = layout["bottom"] - 92
    line(draw, [(x + 12, footer_y - 8), (x + w - 12, footer_y - 8)], theme["stroke"], 1)
    for j, (key, label) in enumerate((("settings", "设置"), ("about", "关于"))):
        y = footer_y + j * 40
        color = theme["accent"] if selected == key else theme["text2"]
        if compact:
            draw_icon(draw, key, x + (w - 20) / 2, y + 8, 20, color)
        else:
            draw_icon(draw, key, x + 16, y + 8, 20, color)
            text(draw, (x + 48, y + 9), label, size=14, fill=theme["text"] if selected == key else theme["text2"],
                 bold=selected == key)


def draw_command_bar(draw: ImageDraw.ImageDraw, layout: dict, theme: dict,
                     labels: bool = True):
    x = layout["content_x"]
    y = layout["command_y"]
    w = layout["content_w"]

    # Search box.
    rounded(draw, (x + 20, y + 10, x + 300, y + 38), 4, fill=theme["card_alt"],
            outline=theme["stroke_strong"], width=1)
    draw_icon(draw, "search", x + 30, y + 17, 16, theme["text2"])
    text(draw, (x + 54, y + 16), "搜索硬件或字段", size=13, fill=theme["text3"])

    commands = [("refresh", "刷新"), ("export", "导出 JSON"), ("copy", "复制摘要"), ("more", "")]
    widths = [92, 132, 116, 40] if labels else [40, 40, 40, 40]
    total = sum(widths)
    cx = x + w - 20 - total
    for (key, label), cw in zip(commands, widths):
        if key == "more":
            rounded(draw, (cx, y + 8, cx + 32, y + 40), 4, fill=theme["card_alt"])
            draw_icon(draw, key, cx + 6, y + 14, 20, theme["text"])
        else:
            draw_icon(draw, key, cx + 8, y + 14, 20, theme["text"])
            if labels:
                text(draw, (cx + 36, y + 16), label, size=13, fill=theme["text"])
        cx += cw


def draw_metric_card(draw: ImageDraw.ImageDraw, box, theme: dict, icon: str,
                     label: str, value: str, subtitle: str, progress: float | None = None,
                     progress_label: str | None = None):
    draw_card(draw, box, theme)
    x1, y1, x2, y2 = box
    draw_icon(draw, icon, x1 + 16, y1 + 16, 20, theme["accent"])
    text(draw, (x1 + 44, y1 + 17), label, size=13, fill=theme["text2"])
    text(draw, (x1 + 16, y1 + 48), value, size=26, fill=theme["text"], bold=True)
    text(draw, (x1 + 16, y1 + 84), subtitle, size=13, fill=theme["text2"])
    if progress is not None:
        draw_progress(draw, x1 + 16, y2 - 18, x2 - x1 - 32, progress, theme, 4)
        if progress_label:
            text(draw, (x2 - 16, y2 - 42), progress_label, size=11, fill=theme["text3"], anchor="rt")


def draw_device_panel(draw: ImageDraw.ImageDraw, box, title: str,
                      groups: list[tuple[str, str, str, list[tuple[str, str]]]], theme: dict):
    draw_card(draw, box, theme)
    x1, y1, x2, y2 = box
    text(draw, (x1 + 16, y1 + 14), title, size=16, fill=theme["text"], bold=True)
    line(draw, [(x1 + 16, y1 + 44), (x2 - 16, y1 + 44)], theme["stroke"], 1)
    cy = y1 + 52
    for icon, category, summary, devices in groups:
        draw_icon(draw, icon, x1 + 16, cy + 1, 16, theme["accent"])
        text(draw, (x1 + 40, cy), category, size=13, fill=theme["text"], bold=True)
        text(draw, (x2 - 16, cy + 1), summary, size=12, fill=theme["text2"], anchor="rt")
        cy += 24
        for name, spec in devices:
            circle(draw, (x1 + 22, cy + 6, x1 + 28, cy + 12), fill=theme["success"])
            text(draw, (x1 + 40, cy), name, size=13, fill=theme["text"])
            text(draw, (x2 - 16, cy + 1), spec, size=12, fill=theme["text2"], anchor="rt")
            cy += 30
        cy += 4


def draw_overview(image: Image.Image, draw: ImageDraw.ImageDraw, layout: dict, theme: dict,
                  multi_device: bool = False):
    draw_nav(draw, layout, theme, "overview")
    draw_command_bar(draw, layout, theme, labels=not layout["compact"])

    x = layout["content_x"] + 24
    w = layout["content_w"] - 48
    y = layout["content_y"] + 20

    text(draw, (x, y), "本机", size=12, fill=theme["text2"])
    text(draw, (x, y + 20), "DESKTOP-7F3A", size=28, fill=theme["text"], bold=True, cjk=False)
    text(draw, (x, y + 58), "MSI Z790MPOWER · Windows 11 专业工作站版 · 10.0.26300", size=14, fill=theme["text2"])
    circle(draw, (x, y + 88, x + 8, y + 96), fill=theme["success"])
    text(draw, (x + 16, y + 84), "采集完成 14:32:08 · 1.73s · 0 错误 · 0 警告", size=12, fill=theme["text2"])
    draw_pill(draw, x + w - 92, y + 24, "9 / 9 完成", theme, "success", 12)

    cards_y = y + 120
    gap = 12
    if layout["compact"]:
        card_w = (w - gap) / 2
        card_h = 124
        positions = [
            (x, cards_y), (x + card_w + gap, cards_y),
            (x, cards_y + card_h + gap), (x + card_w + gap, cards_y + card_h + gap),
        ]
        table_y = cards_y + 2 * card_h + 2 * gap + 24
    else:
        card_w = (w - 3 * gap) / 4
        card_h = 136 if FONT_SCALE > 1.05 else 128
        positions = [(x + i * (card_w + gap), cards_y) for i in range(4)]
        table_y = cards_y + card_h + 24

    metrics = [
        ("cpu", "处理器", "24C / 24T", "i9-14900K · 1.69 GHz", None, None),
        ("memory", "内存", "48 GB", "2 条 · DDR5-7200 · 双通道" if multi_device else "DDR5-7200 · 双通道", 0.5, "2 / 4 插槽"),
        ("gpu", "显卡", "RTX 2080 Ti", "2 个设备 · 11 GB 独显" if multi_device else "11 GB · 独显", None, None),
        ("storage", "存储", "1.4 TB", "2 块 · NVMe + SATA", None, None),
    ]
    for pos, metric in zip(positions, metrics):
        draw_metric_card(draw, (pos[0], pos[1], pos[0] + card_w, pos[1] + card_h), theme, *metric)

    if multi_device:
        panel_gap = 12
        panel_w = (w - panel_gap) / 2
        panel_bottom = layout["bottom"] - 44
        core_groups = [
            ("cpu", "处理器", "24C / 24T", [
                ("i9-14900K", "1.69 GHz · LGA1700"),
            ]),
            ("memory", "内存", "48 GB · 双通道", [
                ("DIMM_A1 · Golden Empire DDR5", "24 GB · 7200 MHz · CL36"),
                ("DIMM_B1 · Golden Empire DDR5", "24 GB · 7200 MHz · CL36"),
            ]),
            ("gpu", "显卡", "2 个设备", [
                ("NVIDIA GeForce RTX 2080 Ti", "11 GB · 独显"),
                ("Intel UHD Graphics", "2 GB · 核显"),
            ]),
            ("storage", "存储", "1.4 TB · 2 块", [
                ("Samsung SSD 980 PRO 1TB", "931.5 GB · NVMe"),
                ("GXF-512 PRO", "476.9 GB · SATA"),
            ]),
        ]
        other_groups = [
            ("os", "操作系统", "64 位", [
                ("Windows 11 专业工作站版", "10.0.26300"),
            ]),
            ("motherboard", "主板", "UEFI", [
                ("MSI Z790MPOWER (MS-7E01)", "BIOS P.60"),
            ]),
            ("network", "网络", "2 个设备", [
                ("Intel Wi-Fi 6E AX211", "Wi-Fi 6E · 已连接"),
                ("Realtek 2.5GbE", "2.5 Gbps · 已连接"),
            ]),
            ("audio", "音频", "正常", [
                ("Realtek High Definition Audio", "板载"),
            ]),
            ("monitor", "显示器", "2 台", [
                ("G322U", "3840×2160 · 120 Hz"),
                ("PHL 275M1RZ", "1920×1080 · 60 Hz"),
            ]),
        ]
        draw_device_panel(draw, (x, table_y, x + panel_w, panel_bottom), "核心硬件", core_groups, theme)
        draw_device_panel(draw, (x + panel_w + panel_gap, table_y, x + w, panel_bottom),
                          "系统与外设", other_groups, theme)
        text(draw, (x + 4, layout["bottom"] - 28),
            "9 / 9 类别完成   ·   1.73s   ·   0 错误   ·   0 警告   ·   14 个设备",
            size=12, fill=theme["text2"])
        return

    # Hardware summary table.
    table_bottom = layout["bottom"] - 44
    draw_card(draw, (x, table_y, x + w, table_bottom), theme)
    text(draw, (x + 16, table_y + 14), "硬件摘要", size=18, fill=theme["text"], bold=True)
    text(draw, (x + w - 16, table_y + 18), "查看全部", size=13, fill=theme["accent"], anchor="rt")
    line(draw, [(x + 16, table_y + 48), (x + w - 16, table_y + 48)], theme["stroke"], 1)

    col_category = x + 16
    col_device = x + 132
    col_spec = x + w - 330
    col_status = x + w - 92
    header_y = table_y + 60
    text(draw, (col_category, header_y), "类别", size=12, fill=theme["text2"], bold=True)
    text(draw, (col_device, header_y), "设备 / 型号", size=12, fill=theme["text2"], bold=True)
    if not layout["compact"]:
        text(draw, (col_spec, header_y), "关键规格", size=12, fill=theme["text2"], bold=True)
    text(draw, (col_status, header_y), "状态", size=12, fill=theme["text2"], bold=True)

    rows = [
        ("os", "操作系统", "Windows 11 专业工作站版", "10.0.26300 · 64 位"),
        ("motherboard", "主板", "MSI Z790MPOWER (MS-7E01)", "BIOS P.60 · UEFI"),
        ("cpu", "处理器", "Genuine Intel(R) Core(TM) i9-14900K", "24 核 · 24 线程 · 1.69 GHz"),
        ("memory", "内存", "Golden Empire DDR5", "48 GB · 7200 MHz · CL36"),
        ("gpu", "显卡", "NVIDIA GeForce RTX 2080 Ti", "11 GB · 独显"),
        ("storage", "存储", "Samsung SSD 980 PRO 1TB", "931.5 GB · NVMe"),
        ("network", "网络", "Intel(R) Wi-Fi 6E AX211 160MHz", "Wi-Fi 6E · 无线"),
        ("audio", "音频", "Realtek High Definition Audio", "板载 · 驱动 6.0.8988.1"),
        ("monitor", "显示器", "G322U", "3840×2160 · 120 Hz"),
    ]
    row_h = 42 if FONT_SCALE > 1.05 else (36 if layout["compact"] else 38)
    visible_rows = rows
    if layout["compact"] or FONT_SCALE > 1.05:
        max_rows = max(1, int((table_bottom - (header_y + 28) - 10) / row_h))
        visible_rows = rows[:max_rows]
    for i, (icon, category, device, spec) in enumerate(visible_rows):
        ry = header_y + 28 + i * row_h
        if i > 0:
            line(draw, [(x + 16, ry - 7), (x + w - 16, ry - 7)], theme["stroke"], 1)
        draw_icon(draw, icon, col_category, ry + 1, 16, theme["text2"])
        text(draw, (col_category + 24, ry + 1), category, size=13, fill=theme["text"])
        text(draw, (col_device, ry + 1), device, size=13, fill=theme["text"])
        if not layout["compact"]:
            text(draw, (col_spec, ry + 1), spec, size=13, fill=theme["text2"])
        draw_pill(draw, col_status, ry - 3, "正常", theme, "success", 11)

    if (layout["compact"] or FONT_SCALE > 1.05) and len(visible_rows) < len(rows):
        track_x = x + w - 10
        track_top = header_y + 28
        track_bottom = table_bottom - 14
        rounded(draw, (track_x, track_top, track_x + 4, track_bottom), 2, fill=theme["stroke"])
        thumb_h = max(24, (track_bottom - track_top) * len(visible_rows) / len(rows))
        rounded(draw, (track_x, track_top, track_x + 4, track_top + thumb_h), 2, fill=theme["text3"])

    text(draw, (x + 4, layout["bottom"] - 28),
        "9 / 9 类别完成   ·   1.73s   ·   0 错误   ·   0 警告   ·   13 个设备",
        size=12, fill=theme["text2"])


def property_row(draw: ImageDraw.ImageDraw, x: float, y: float, w: float,
                 label: str, value: str, theme: dict, mono: bool = False):
    text(draw, (x, y), label, size=13, fill=theme["text2"])
    text(draw, (x + 148, y), value, size=13, fill=theme["text"], mono=mono)


def property_card(draw: ImageDraw.ImageDraw, box, title: str, rows: list[tuple[str, str, bool]],
                  theme: dict):
    draw_card(draw, box, theme)
    x1, y1, x2, y2 = box
    text(draw, (x1 + 16, y1 + 14), title, size=16, fill=theme["text"], bold=True)
    line(draw, [(x1 + 16, y1 + 44), (x2 - 16, y1 + 44)], theme["stroke"], 1)
    for i, (label, value, mono) in enumerate(rows):
        property_row(draw, x1 + 16, y1 + 58 + i * 34, x2 - x1 - 32, label, value, theme, mono)


def draw_cpu_detail(image: Image.Image, draw: ImageDraw.ImageDraw, layout: dict, theme: dict):
    draw_nav(draw, layout, theme, "cpu")
    draw_command_bar(draw, layout, theme, labels=True)
    x = layout["content_x"] + 24
    w = layout["content_w"] - 48
    y = layout["content_y"] + 20

    draw_icon(draw, "back", x, y + 4, 20, theme["text2"])
    text(draw, (x + 32, y), "处理器", size=28, fill=theme["text"], bold=True)
    text(draw, (x + 32, y + 40), "Genuine Intel(R) Core(TM) i9-14900K", size=14, fill=theme["text2"])
    circle(draw, (x + 32, y + 70, x + 40, y + 78), fill=theme["success"])
    text(draw, (x + 48, y + 66), "正常 · 采集于 14:32:08", size=12, fill=theme["text2"])
    draw_pill(draw, x + w - 92, y + 8, "正常", theme, "success", 12)

    cards_y = y + 104
    gap = 12
    card_w = (w - 3 * gap) / 4
    metrics = [
        ("cpu", "核心数", "24", "Performance cores"),
        ("cpu", "线程数", "24", "24 logical processors"),
        ("memory", "基础频率", "1.69 GHz", "Max Clock Speed"),
        ("about", "当前负载", "25.7%", "采样于 14:32:08"),
    ]
    for i, metric in enumerate(metrics):
        draw_metric_card(draw, (x + i * (card_w + gap), cards_y,
                                x + i * (card_w + gap) + card_w, cards_y + 128), theme, *metric)

    grid_y = cards_y + 152
    col_gap = 12
    col_w = (w - col_gap) / 2
    card_h = 224 if FONT_SCALE > 1.05 else 208
    property_card(draw, (x, grid_y, x + col_w, grid_y + card_h), "处理器信息", [
        ("名称", "Genuine Intel(R) Core(TM) i9-14900K", False),
        ("厂商", "GenuineIntel", False),
        ("架构", "x64", False),
        ("插槽", "LGA1700", False),
        ("指令集", "SSE / SSE2 / AVX / AVX2 / AVX-512", False),
    ], theme)
    property_card(draw, (x + col_w + col_gap, grid_y, x + w, grid_y + card_h), "缓存与电压", [
        ("L2 缓存", "32 MB", False),
        ("L3 缓存", "36 MB", False),
        ("核心电压", "1.35 V", False),
        ("TDP", "125 W", False),
        ("制程", "Intel 7", False),
    ], theme)

    grid_y2 = grid_y + card_h + 12
    property_card(draw, (x, grid_y2, x + col_w, layout["bottom"] - 24), "状态", [
        ("虚拟化", "已支持", False),
        ("当前负载", "25.7%", False),
        ("采集时间", "2026-10-19 14:32:08", False),
        ("状态", "正常", False),
    ], theme)
    property_card(draw, (x + col_w + col_gap, grid_y2, x + w, layout["bottom"] - 24), "设备标识", [
        ("设备 ID", "PCI\\VEN_8086&DEV_0001", True),
        ("类别", "处理器", False),
        ("驱动", "Microsoft 硬件驱动", False),
        ("采集模块", "collectors.cpu", True),
    ], theme)


def settings_row(draw: ImageDraw.ImageDraw, x: float, y: float, w: float,
                 title: str, subtitle: str, theme: dict, toggle: bool | None = None,
                 value: str | None = None):
    text(draw, (x, y), title, size=14, fill=theme["text"])
    text(draw, (x, y + 24), subtitle, size=12, fill=theme["text2"])
    if toggle is not None:
        draw_toggle(draw, x + w - 40, y + 10, toggle, theme)
    elif value is not None:
        rounded(draw, (x + w - 130, y + 6, x + w, y + 38), 4, fill=theme["card_alt"],
                outline=theme["stroke_strong"], width=1)
        text(draw, (x + w - 118, y + 13), value, size=13, fill=theme["text"])
        draw_icon(draw, "chevron", x + w - 24, y + 14, 14, theme["text2"])


def draw_settings(image: Image.Image, draw: ImageDraw.ImageDraw, layout: dict, theme: dict):
    draw_nav(draw, layout, theme, "settings")
    draw_command_bar(draw, layout, theme, labels=True)
    x = layout["content_x"] + 24
    w = layout["content_w"] - 48
    y = layout["content_y"] + 20

    text(draw, (x, y), "设置", size=28, fill=theme["text"], bold=True)
    text(draw, (x, y + 40), "管理采集、显示和 Windows 集成选项", size=14, fill=theme["text2"])

    subnav_w = 190
    sub_x = x
    sub_y = y + 88
    for i, label in enumerate(("常规", "采集类别", "外观", "高级", "关于")):
        ry = sub_y + i * 40
        if i == 0:
            rounded(draw, (sub_x, ry, sub_x + subnav_w, ry + 36), 4, fill=theme["accent_bg"])
            draw.rectangle((px(sub_x), px(ry + 8), px(sub_x + 3), px(ry + 28)), fill=theme["accent"])
        text(draw, (sub_x + 14, ry + 9), label, size=14,
             fill=theme["text"] if i == 0 else theme["text2"], bold=i == 0)

    panel_x = x + subnav_w + 24
    panel_w = w - subnav_w - 24
    py = sub_y
    draw_card(draw, (panel_x, py, panel_x + panel_w, py + 190), theme)
    text(draw, (panel_x + 16, py + 14), "启动", size=16, fill=theme["text"], bold=True)
    line(draw, [(panel_x + 16, py + 44), (panel_x + panel_w - 16, py + 44)], theme["stroke"], 1)
    settings_row(draw, panel_x + 16, py + 58, panel_w - 32, "启动时自动采集", "打开 HWInfo 时自动读取硬件信息", theme, toggle=True)
    settings_row(draw, panel_x + 16, py + 116, panel_w - 32, "恢复上次视图", "记住最近使用的类别和窗口大小", theme, toggle=True)

    py2 = py + 202
    draw_card(draw, (panel_x, py2, panel_x + panel_w, py2 + 240), theme)
    text(draw, (panel_x + 16, py2 + 14), "采集", size=16, fill=theme["text"], bold=True)
    line(draw, [(panel_x + 16, py2 + 44), (panel_x + panel_w - 16, py2 + 44)], theme["stroke"], 1)
    settings_row(draw, panel_x + 16, py2 + 58, panel_w - 32, "默认并行采集（CLI）", "GUI 使用顺序采集以避免 COM 竞态", theme, toggle=True)
    settings_row(draw, panel_x + 16, py2 + 116, panel_w - 32, "单模块软超时", "仅对 CLI 并行采集生效", theme, value="10 秒")
    settings_row(draw, panel_x + 16, py2 + 174, panel_w - 32, "采集磁盘健康信息", "需要管理员权限，可能增加采集耗时", theme, toggle=False)

    py3 = py2 + 252
    draw_card(draw, (panel_x, py3, panel_x + panel_w, layout["bottom"] - 24), theme)
    text(draw, (panel_x + 16, py3 + 14), "显示", size=16, fill=theme["text"], bold=True)
    line(draw, [(panel_x + 16, py3 + 44), (panel_x + panel_w - 16, py3 + 44)], theme["stroke"], 1)
    settings_row(draw, panel_x + 16, py3 + 58, panel_w - 32, "显示字段标签", "在详情页显示属性名称", theme, toggle=True)
    settings_row(draw, panel_x + 16, py3 + 116, panel_w - 32, "显示空值字段", "将无法读取的字段显示为“—”", theme, toggle=False)


def render_overview(theme: dict, path: Path, compact: bool = False, font_scale: float = 1.0,
                    multi_device: bool = False):
    global FONT_SCALE
    FONT_SCALE = font_scale
    width, height = (1100, 900) if compact else (1440, 900)
    image, draw, layout = draw_window_base(width, height, theme, compact=compact)
    draw_overview(image, draw, layout, theme, multi_device=multi_device)
    image.convert("RGB").save(path, quality=95)


def render_cpu_detail(path: Path, font_scale: float = 1.0):
    global FONT_SCALE
    FONT_SCALE = font_scale
    image, draw, layout = draw_window_base(1440, 900, LIGHT)
    draw_cpu_detail(image, draw, layout, LIGHT)
    image.convert("RGB").save(path, quality=95)


def render_settings(path: Path):
    image, draw, layout = draw_window_base(1440, 900, LIGHT)
    draw_settings(image, draw, layout, LIGHT)
    image.convert("RGB").save(path, quality=95)


def render_contact_sheet(paths: list[tuple[str, Path]], output: Path):
    thumb_w = 720
    gap = 28
    label_h = 34
    rows = math.ceil(len(paths) / 2)
    row_h = 600
    sheet_h = int(70 + rows * (row_h + label_h + gap))
    sheet = Image.new("RGB", (thumb_w * 2 + gap * 3, sheet_h), "#E8EDF2")
    draw = ImageDraw.Draw(sheet)
    text(draw, (gap, 20), "HWInfo · Windows 11 GUI Mockups", size=24, fill="#1B1B1B", bold=True, cjk=False)
    for i, (label, path) in enumerate(paths):
        img = Image.open(path).convert("RGB")
        ratio = thumb_w / img.width
        img = img.resize((thumb_w, int(img.height * ratio)), Image.Resampling.LANCZOS)
        col = i % 2
        row = i // 2
        x = gap + col * (thumb_w + gap)
        y = int(70 + row * (row_h + label_h + gap))
        sheet.paste(img, (x, y))
        text(draw, (x, y + img.height + 8), label, size=15, fill="#1B1B1B")
    sheet.save(output, quality=95)


def main():
    files = [
        ("01 · 总览 / 浅色", OUT / "01-overview-light.png"),
        ("02 · 处理器详情 / 浅色", OUT / "02-cpu-detail-light.png"),
        ("03 · 设置 / 浅色", OUT / "03-settings-light.png"),
        ("04 · 总览 / 深色", OUT / "04-overview-dark.png"),
        ("05 · 紧凑窗口 / 图标导航", OUT / "05-overview-compact.png"),
        ("06 · 总览 / 大字 + 内容精简", OUT / "06-overview-large-text.png"),
        ("07 · 处理器详情 / 大字", OUT / "07-cpu-detail-large-text.png"),
        ("08 · 总览 / 多设备分组", OUT / "08-overview-multi-device.png"),
    ]
    render_overview(LIGHT, files[0][1])
    render_cpu_detail(files[1][1])
    render_settings(files[2][1])
    render_overview(DARK, files[3][1])
    render_overview(LIGHT, files[4][1], compact=True)
    render_overview(LIGHT, files[5][1], font_scale=1.12)
    render_cpu_detail(files[6][1], font_scale=1.12)
    render_overview(LIGHT, files[7][1], font_scale=1.08, multi_device=True)
    render_contact_sheet(files, OUT / "00-contact-sheet.png")
    print(f"Rendered {len(files)} mockups to {OUT}")


if __name__ == "__main__":
    main()
