# HWInfo — Windows 硬件检测工具

类似于「鲁大师」硬件检测功能的轻量级 Windows 工具，采集并展示 9 大类硬件信息（操作系统 / 主板 / CPU / 内存 / 显卡 / 存储 / 网络 / 音频 / 显示器），提供 CLI 命令行与 Windows 11 风格 GUI 桌面应用两种形态。

## 功能

- **9 大类硬件采集**：并行采集，全量耗时约 1.3~2s，单模块失败不影响整体
- **多设备总览**：多条内存、多张显卡、多张网卡、多块磁盘逐台显示；显示器在详情页展示
- **Windows 11 GUI**：左侧导航、顶部命令栏、双栏硬件分组、类别详情页、Settings 式设置页
- **大字与密度**：紧凑 / 标准 / 大三档密度，默认标准大字，正文 15px
- **主题**：浅色 / 深色 / 跟随 Windows 系统
- **CLI 模式**：美化终端输出、JSON 输出、brief 简洁模式、`--debug` 调试
- **NVIDIA 显卡增强**：通过 pynvml 补充负载 / 显存实时数据
- **离线 PCI ID 数据库**：内置 `data/pci.ids`，品牌翻译不依赖网络
- **显示控制**：配置文件 `config.yaml` 或设置页控制各类别的采集与显示
- **搜索与导出**：`Ctrl+F` 搜索字段或设备，`Ctrl+E` 导出 JSON

## 环境要求

| 项目 | 要求 |
|------|------|
| Python | ≥ 3.10 |
| 操作系统 | Windows 10 / 11 (64-bit)，WMI 服务正常 |
| 权限 | 非必需；管理员可获取更完整的磁盘健康信息 |
| GUI | PySide6 6.5+ |

## 安装

```bash
pip install -r requirements.txt
# 或
pip install -e .
```

安装后可使用：

```bash
hwinfo cpu gpu --json
```

## 使用方法

### GUI（推荐）

```bash
python main.py
# 或双击 dist\HWInfo.exe
```

### CLI

```bash
# 采集并显示全部硬件信息
python main.py all

# 只看指定类别
python main.py cpu gpu memory

# 隐藏某些类别
python main.py all --hide audio,os

# JSON 格式输出
python main.py all --json

# 简洁模式
python main.py all --brief

# 版本 / 调试
python main.py --version
python main.py all --debug
```

## GUI 快捷键

| 操作 | 快捷键 |
|---|---|
| 刷新 / 重新采集 | `F5` / `Ctrl+R` |
| 导出 JSON | `Ctrl+E` |
| 搜索 | `Ctrl+F` |
| 设置 | `Ctrl+,` |
| 返回总览 | `Alt+Left` / `Esc` |
| 复制摘要 | `Ctrl+Shift+C` |

## 配置

程序同目录下的 `config.yaml`（无则使用 `config/default.yaml`）：

```yaml
display:
  os: true
  motherboard: true
  cpu: true
  memory: true
  gpu: true
  storage: true
  network: true
  audio: true
  monitor: true

collect:
  timeout: 10
  parallel: true

gui:
  theme: system
  density: standard
  on_top: false
  zoom: 1.0
  show_labels: true
  show_empty: false
```

## 打包为 EXE

```bash
build\build.bat
# 产物: dist\HWInfo.exe（单文件，双击运行 GUI）
```

打包包含 `data/pci.ids`、应用图标和 `config/default.yaml`。

## 测试

```bash
python -m pytest
# 当前 177 个用例通过
```

覆盖采集解析、GPU 分类、CLI 类别解析、格式化输出、pci.ids、配置、调度、GUI 组件、多设备总览、详情/设置页、离屏集成链路与导出。

## 目录结构

```text
main.py          入口（无参数 → GUI，有参数 → CLI）
cli/             CLI 解析与执行
gui/
  shell.py       左侧导航 + 顶部命令栏
  components.py  指标卡、设备组、属性组、InfoBar、开关等通用组件
  pages/         总览、类别详情、设置、关于
  theme.py       Windows 11 / Fluent 2 主题 token 与 QSS
  worker.py      后台顺序采集线程
core/            核心调度（CollectorManager、注册表、常量）
collectors/      9 个采集模块
formatters/      输出格式化（terminal / json）
utils/           WMI 封装、pci.ids、注册表、PowerShell、格式化、日志
config/          默认配置
data/pci.ids     PCI ID 离线数据库
build/           PyInstaller 打包配置
tests/           单元与 GUI 集成测试
docs/            需求、设计、GUI 规范与后端优化计划
prototypes/      GUI 视觉原型与草图（不参与打包）
```

## 设计文档

- [Windows 11 GUI 设计规范](docs/GUI设计规范-Windows11.md)
- [高保真草图与网页预览](prototypes/windows11/README.md)
