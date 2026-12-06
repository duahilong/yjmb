# Changelog

## [0.2.0] - 2026-12-06

### Added

- Windows 11 / Fluent 2 风格 GUI：左侧导航、顶部命令栏、总览、类别详情、设置、关于。
- 多设备总览：逐条显示内存、逐张显示显卡/网卡、逐块显示磁盘、逐台显示显示器。
- 浅色 / 深色 / 跟随系统主题，紧凑 / 标准 / 大三档密度。
- 全局搜索、JSON 导出、复制摘要、键盘快捷键。
- 明暗主题与系统字体显式注册，避免打包环境缺字。
- `config/default.yaml` 纳入 EXE 打包资源。
- `hwinfo` 命令入口与 setuptools 包发现配置。

### Changed

- GUI 默认字体升级为 15px 正文、30px 标题/指标。
- 设置由对话框改为完整页面，保存失败会明确提示。
- GUI 关窗时等待采集线程结束，避免 `QThread: Destroyed while thread is still running`。
- CLI 采集失败时返回非零退出码，便于自动化。
- 版本号从 `0.1.0` 升级到 `0.2.0`。

### Fixed

- 修复 PySide6 6.9 下 `QShortcut` 导入位置与 `QToolButton.setIconSize` 参数问题。
- 修复离屏/打包环境 Qt 找不到系统中文字体导致方框的问题。
- 修复旧画板接口与新版 GUI 集成测试不一致。
- 修复深色系统主题下标题栏/导航/卡片颜色混搭：主题在页面创建前加载，并同步 Qt Palette 与 Windows 深色标题栏。
- 修复总览嵌套滚动和设备行宽为 0 导致行高膨胀：改为单层滚动、紧凑双栏，所有 9 类和示例设备可在 1440×900 一屏显示。
- 默认主题改为跟随 Windows 系统。
- 修复切换标签/刷新时大量 Qt 控件闪现：重绘清理旧控件不再调用 `setParent(None)`，避免旧控件临时变成顶层 Windows 窗口。
- 统一总览四张指标卡高度，解决卡片大小不一致。
- 主板芯片组指标改为简短摘要（如 Intel Z790 / Intel LPC / eSPI），完整名称保留在详细信息中。
- 修复详情页属性组被压缩、内容画到卡片外的问题；滚动区现在按真实内容高度展开。
- 总览页移除显示器分组，左侧导航与显示器详情页保留。
- 修复内存/存储指标卡文字被固定高度压缩：MetricCard 高度统一为 152px，并压缩内部间距。
- 主板芯片组改为优先使用 pci.ids 设备名 + 主板型号推断，真实采集结果从 LPC/eSPI 控制器名称修正为 Intel Z790；总览不再重复显示芯片组。
- 内存设备名称格式化为“通道 A / 通道 B + 厂商 + 型号”，详情页同步使用通道名称。

### Verification

- `python -m pytest -q`：**177 passed**（新增标签切换不产生顶层窗口、指标卡等高、芯片组摘要与采集归一化、内存通道名称回归测试）。
- `python -m compileall -q gui config core collectors formatters cli utils main.py`：通过。
- PyInstaller 6.12.0 单文件构建成功：`dist/HWInfo.exe`。
- EXE 启动冒烟：主窗口标题 `HWInfo - Windows 硬件检测工具`，进程响应正常，可正常关闭。
- 最终 EXE：50,541,813 字节，SHA256 `0BDAE0FA3267F3C8BBA33EC4A727B937A5334ACD3D99B5554BDEF5966149546E`。
- 弹窗回归：EXE 刷新前后可见顶层窗口数量始终为 1。
