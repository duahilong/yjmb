# 总览页实时监控卡与响应式布局

> 记录 0.2.8 ~ 0.4.0 这一轮开发的完整设计、实测数据与踩过的坑。
> 数据源细节见 [lhm-integration.md](lhm-integration.md)，视觉规范见
> [GUI设计规范-Windows11.md](GUI设计规范-Windows11.md) §4.1。

## 1. 为什么改

原来的四张指标卡是静态摘要：处理器卡显示「24 核 · 24 线程 · 1.69 GHz」，
内存卡显示「48.0 GB · 2 条 · 双通道」。这些值采一次就不再变，看不出机器当时在干什么。

Coke 的要求是**像任务管理器那样**：处理器卡显示实时占用曲线，并叠加 CPU 温度、
风扇转速；内存卡同样显示占用，并叠加每根内存条的温度。

## 2. 卡片结构

```
┌──────────────────────────────────────────┐
│ [icon] 处理器   46 °C · 1327 RPM · 38 W  │  ← 标题行 + 参数（右对齐）
│ 25%                                      │  ← 大数字
│ ┌──────────────────────────────────────┐ │
│ │        60 点占用曲线（面积图）        │ │  ← 弹性高度
│ └──────────────────────────────────────┘ │
└──────────────────────────────────────────┘
```

| 卡片 | 大数字 | 参数行 | 曲线 |
|---|---|---|---|
| 处理器 | CPU 占用 % | 温度 · 风扇 · 功耗 | CPU 占用率 |
| 内存 | 内存占用 % | 每根内存条的 DIMM 温度 | 内存占用率 |
| 显卡 / 存储 | 保持原静态摘要 | — | — |

容量、通道、核心数、频率等信息**没有丢**，仍在左侧「核心硬件」列表里。

## 3. 数据源与节奏（实测决定，不是拍脑袋）

| 指标 | 来源 | 单次成本 | 采样节奏 |
|---|---|---|---|
| CPU 占用 | `psutil.cpu_percent` | 1~5 ms | 每秒 |
| 内存占用 | `psutil.virtual_memory()` | 1~5 ms | 每秒 |
| CPU 温度/风扇/功耗 | LHM `cpu` + `motherboard` | **refresh 375 ms** | 每 3 次采样（约 3 秒） |
| DIMM 温度 | LHM `memory`（SPD） | 打开 **2332 ms**（一次性）+ 每次 30 ms | 同上一档 |

关键判断：**1Hz 连续调 LHM 会吃掉近 40% 单核**，所以 psutil 与 LHM 必须分节奏。
测量脚本：`tools/bench_live_refresh.py`。

实测（管理员，本机）：

```
cpu+motherboard : open 817ms, refresh 405/375/... ms（稳定约 377）
cpu only        : open 419ms, refresh 约 379 ms
含 memory 组     : open 3148ms, refresh 425ms
```

## 4. 线程与资源约束

采样跑在 `gui/live_cpu.py` 的 `LiveCpuWorker`（QThread）里。

| 约束 | 原因 | 做法 |
|---|---|---|
| LHM `Computer` 不能跨线程 | pythonnet/CLR 对象亲和 | 整个生命周期都在采样线程内 |
| 只在总览页运行 | 每次 refresh 375ms，不该在后台白烧 | `MainWindow.navigate` 起停 |
| 采集前必须停 | 采集批次会另开一个 Computer，两个同时持 PawnIO 句柄有风险 | `start_collect()` 先 stop，`_on_worker_finished` 再 start |
| 关窗要释放 | 会话持有驱动句柄 | `closeEvent` → `stop_live_cpu()` |
| 打开期间不能空白 | 内存组 SPD 要 2.3 秒 | 先发一帧只有 psutil 的采样（`sensors_ready: false`） |

信号只连一次，worker 实例长期复用（`worker()` / `start_live_cpu()` / `stop_live_cpu()`），
避免反复 `disconnect` 触发 Qt 警告。

## 5. 三个布局坑

### 5.1 长文案会把卡片撑宽

右上角参数若用普通 `QLabel`，`minimumSizeHint` 等于整段文字宽度。栅格必须容纳
这张卡的最小宽度 → **处理器卡比其它三张宽，且窗口变窄也压不下去**。

修法：四张卡统一 `setMinimumWidth(theme.sp(190))`，按 stretch 均分。
实测四卡宽度差 ≤ 1px。

### 5.2 空间不够要折行，不要省略号

一度用自绘省略的 `ElidedLabel`，把 `46 °C · 1327 RPM · 38 W` 截成
`46 °C · 1327 RP…`。实测证明这是不必要的：

```
卡片 182px = 边距 20 + 间距 10 + 标题 24 + 数值 46 + 曲线 80
曲线最小只需 46px  →  标题行撑到两行（+16px）后曲线仍有 52px
```

现在改为标题行内 `wordWrap` 折行，文字完整保留。测量脚本：`tools/probe_card_space.py`。

### 5.3 折行不能靠 `setText(省略后文本)`

若在 `setText()` 里写入省略后的文本，`sizeHint` 会跟着变小 → 布局只给几个像素
→ 越缩越小，最后只剩「…」。同理，标签用 `Ignored` 水平策略会被布局给 0 宽，
文字直接消失。正确做法：`setText` 只存原文，绘制/折行时再处理。

## 6. 响应式换行（`gui/components.py::ResponsiveGrid`）

| 区域 | 最小项宽 | 列数 | 切换点 |
|---|---|---|---|
| 指标卡 | 230px | 4 ↔ 2（**跳过 3**，避免 3+1 落单） | 内容宽 ≥ 956px |
| 左右面板 | 380px | 2 → 1（上下堆叠） | 内容宽 ≥ 774px |

列数没变化时不重排，避免拖动窗口反复重建布局造成闪烁。

实测：

```
窗宽  940 → 指标 2 列（353）+ 面板 1 列
窗宽 1000 → 指标 2 列（373）+ 面板 1 列
窗宽 1200 → 指标 4 列（231）+ 面板 2 列
窗宽 1440 → 指标 4 列（291）+ 面板 2 列
窗宽 1900 → 指标 4 列（408）+ 面板 2 列
```

## 7. DIMM 温度必须过滤"假温度"

`memory` 节点下的 `Temperature` 传感器有一大半不是读数：

| 传感器名 | 典型值 | 是否显示 |
|---|---|---|
| `DIMM #0` / `DIMM #2` | 30.5 / 29.25 °C | ✅ |
| `Thermal Sensor High Limit` | 55.0 | ❌ SPD 告警阈值 |
| `Thermal Sensor Critical High Limit` | 85.0 | ❌ 上限阈值 |
| `Thermal Sensor Low Limit` | 0.0 | ❌ 下限阈值 |
| `Temperature Sensor Resolution` | 0.25 | ❌ 分辨率 |

`utils/lhm/memory_info.py` 用正则 `^DIMM #?N$` 判定，并排除含
`limit` / `resolution` / `threshold` 的名字，结果按 DIMM 编号排序。
**不做这层过滤，卡片上会冒出 55 °C / 85 °C / 0.25 °C 三个假温度。**

## 8. 读不到时的表现（不编数据）

| 情况 | 卡片显示 |
|---|---|
| 非管理员 | 参数行显示「需管理员权限」/「内存温度需管理员权限」 |
| LHM 打开失败 | 显示 `session.error` 的具体文本 |
| 还没收到采样 | 大数字「—」，副标题「正在等待采样」 |
| 内存有温度但只有一根 | 只显示一个温度 |
| 内存一根都读不到温度 | 「内存温度需管理员权限」 |

## 9. 验证记录

| 项 | 结果 |
|---|---|
| CPU 温度/风扇（管理员） | 9 秒 7 个采样点，46~47 °C、1363~1400 RPM、40~45 W 全有值 |
| 内存 + DIMM 温度（管理员） | 8 次采样 7 次带温度，`DIMM #0` 30.5 °C、`DIMM #2` 29.25 °C，占用 41% |
| 四卡等宽 | 1200/1440/1900 宽度下差值 ≤ 1px |
| 折行 | 卡片 233px 时参数折两行、曲线仍有 52px |
| 测试 | 282 passed |

## 10. 相关工具脚本

| 脚本 | 用途 |
|---|---|
| `tools/bench_live_refresh.py` | 量 LHM 持续刷新开销（判断能否 1Hz） |
| `tools/verify_live_cpu.py` | 管理员下验证 CPU 温度/风扇采样 |
| `tools/verify_live_memory.py` | 管理员下验证内存占用/DIMM 温度采样 |
| `tools/probe_mem_temp.py` | dump `memory` 节点全部传感器，确认哪几个是读数 |
| `tools/probe_card_space.py` | 量卡片内部高度分配（判断折行有没有地方） |
| `tools/probe_card_size.py` | 量不同窗口宽度下的卡片尺寸 |
| `tools/probe_app_label.py` | 量标签实际拿到多少宽度（排查"只剩…"） |
| `prototypes/windows11/capture_live_cpu.py` | 离屏渲染总览截图 |
