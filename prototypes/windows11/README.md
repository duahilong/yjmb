# HWInfo · Windows 11 GUI 草图

按 [GUI设计规范-Windows11.md](../../docs/GUI设计规范-Windows11.md) 制作的高保真静态草图。

> **2026-12-24**：下面「预览」与 `gallery.html` 引用的 `out/*.png` 已从版本库移除（体积大、可重新渲染）。
> 先跑文末「重新渲染」的命令才会生成。

## 预览

- [总览 / 浅色](out/01-overview-light.png)
- [处理器详情 / 浅色](out/02-cpu-detail-light.png)
- [设置 / 浅色](out/03-settings-light.png)
- [总览 / 深色](out/04-overview-dark.png)
- [紧凑窗口 / 图标导航](out/05-overview-compact.png)
- [总览 / 大字 + 内容精简](out/06-overview-large-text.png)
- [处理器详情 / 大字](out/07-cpu-detail-large-text.png)
- [总览 / 多设备分组](out/08-overview-multi-device.png)
- [总览图](out/00-contact-sheet.png)
- [网页预览](gallery.html)

## 说明

- 使用 mock 数据，不连接真实硬件。
- 只用于视觉和布局评审，不是正式 GUI。
- 没有修改 `gui/` 下的正式代码。
- 字体使用系统已有的 Segoe UI / Microsoft YaHei UI / Consolas。
- 图标由脚本绘制，应用图标复用 `assets/hwinfo.ico`。

## 重新渲染

```powershell
python prototypes/windows11/render_mockups.py
```

输出目录：`prototypes/windows11/out/`。
