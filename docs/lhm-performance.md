# LHM 性能与运行时（0.8.0 实测数据）

本文件记录 `LibreHardwareMonitorLib` 接入的**开销构成**与对应的优化手段。
改这层代码前请先看这里的数字，避免“优化了不痛的地方”。

环境：i3-10100 / B460 / GTX 1660 SUPER / NVMe + HDD，管理员，.NET Framework 4.8（netfx）。

## 1. 运行时选择

| 方案 | 用户要装什么 | EXE 体积 | `import clr` | `Computer.Open()` |
|---|---|---|---|---|
| **net472 + netfx（当前）** | **无**（Win10/11 自带 4.8） | **57 MB** | **0.43 s** | **0.48 s** |
| net10.0 + coreclr（系统装） | .NET 10 | 57 MB | 0.50 s | 0.70 s |
| net10.0 + coreclr（内嵌） | 无 | 96 MB | 0.50 s | 0.70 s + 首启多解压 |

传感器数量三者一致（cpu 35/35、gpu 35/35、主板 22/19、内存 42/42、存储 30/26）。

## 2. 刷新成本拆解

LHM 的“刷新”其实是两件事，开销差了两个数量级：

| 操作 | 单次耗时 | 说明 |
|---|---|---|
| `computer.Accept(visitor)` | **60~110 ms** | 让**驱动重新采样**（CPU 频率/温度/功耗、GPU、SMART） |
| 读 `sensor.Value`（全部 96 个） | **1.5~2.4 ms** | 只是取缓存值 |

各组/各硬件的 `Accept` 成本（实测）：

| 硬件 | 单次 Update |
|---|---|
| 机械硬盘 ST1000VX005 | **144.7 ms** |
| 显卡 GTX 1660 SUPER | **91.7 ms** |
| CPU i3-10100 | **54~74 ms** |
| 主板 SuperIO（ITE IT8613E） | 2.6 ms |
| 内存节点（Virtual/Total/DIMM） | 0.1~0.2 ms |

> 结论：**不要为了“刷新一下”去 `Accept` 全树**。总览的实时卡片只要 CPU/主板/内存，
> 显卡与存储的 Accept 完全是浪费。

## 3. 优化手段（session.py）

| API | 用途 | 成本 |
|---|---|---|
| `refresh()` | 完整刷新：`Accept` 全树 + 完整 dump | 62~110 ms |
| `refresh_values()` | 只读值（保留各字段），可选 `max_age_s` 自动补偿一次 Accept | **2.4 ms** |
| `refresh_values_for(categories, max_age_s)` | 只对指定类别的硬件 `Accept`；**命中 `max_age_s` 的那一帧才真 Accept** | 读值帧 2.4 ms / Accept 帧取决于命中项（CPU 54~74 ms） |
| `refresh_hardware(predicate)` | 手动精确控制刷哪几个硬件 | 取决于命中项 |

两个关键实现细节：

1. **骨架缓存**（`_sensor_meta`）：完整 dump 时记下每个传感器的静态字段
   （name/type/unit/identifier/index/controllable，以及当时的 min/max），之后
   每帧只重读 `Value`，96~99 个传感器从 12 ms 降到 4 ms。
   - `min` / `max` 会被 `Accept`（`hw.Update()`）改写，所以 `refresh_hardware()`
     在 Accept 之后会**作废对应硬件的骨架缓存**，下一帧重建 —— 不会把旧的
     min/max 一直带下去（0.9.2 修的 bug）。
   - 缓存按「硬件 Identifier + 传感器数量 + **首尾传感器名字**」校验，硬件树
     结构变化（热插拔、传感器重排）就退回完整 `_dump`。
   - 以上行为由 `tests/test_lhm_fast_refresh.py` 覆盖（回退修复即失败）。
2. **新鲜度控制**：`max_age_s=1.0` 表示“最多 1 秒必须真正 Accept 一次”。
   这样温度/负载不会读旧值，又不会每帧都让驱动重新采样。
   从没被 Accept 过的硬件（新出现/热插拔）没有时间戳，会被强制先 Accept 一次。

实时监控（`gui/live_cpu.py`）的参数：

- `SENSOR_MAX_AGE_S = 1.0`
- `LIVE_CATEGORIES = ("cpu", "motherboard", "memory")`
- 传感器组默认 **只开 cpu + motherboard**；`memory`（DIMM SPD）Open 要多花
  **4.6 秒**，默认不开。代价：内存卡片不显示 DIMM 温度
  （副标题留空，不再谎报“需管理员权限”）。
  需要时在 `config.yaml` 里设 `lhm.memory_spd: true` —— 采样线程的
  `LiveCpuWorker._live_groups()` 只看这一项，**不需要**再改 `lhm.sensor_groups`
  （那个是采集流程用的）。

## 4. 启动耗时构成（EXE，实测打点）

`debug.cfg` 里写 `startup_trace=1` 可拿到同样的日志。

| 阶段 | 耗时 |
|---|---|
| 进程启动 → 分发 GUI | ~32 ms |
| 导入 PySide6 | ~120 ms |
| 预热采集依赖（pythoncom/wmi/pynvml） | ~62 ms |
| QApplication 创建 | ~35 ms |
| 主题/偏好读取 | ~28 ms |
| **主窗口构建**（导航栏 293 + 总览页 629 + appearance 256 + 杂项） | **~1200 ms** |
| 窗口 show → 首帧 | ~60 ms |
| **首次可见** | **~3.7 s（含单文件 EXE 解压 ~1.5 s）** |

已做的启动优化：

- 设置页 / 关于页**懒加载**（首次点进去才构造）：省 294 ms，
  窗口构建 1271 → 1207 ms。
- 总览页（629 ms）仍是大头，主要由大量 QLabel/QSS 样式应用组成；
  进一步优化需要减少首屏控件数量，属于 GUI 重构范围。

## 5. 采集耗时

| 场景 | 总耗时 |
|---|---|
| CLI/Manager 并行（4 线程以上） | 1.4~2.2 s（storage 1.1~1.5s、network 0.7~1.0s 是瓶颈） |
| GUI 顺序采集（旧行为） | 5.8 s |
| GUI 并行（当前，尊重 `collect.parallel`） | **~1.6 s** |

GUI 之前写死 `parallel=False`，理由是“win32com 动态分发首次属性访问并发互等”。
实测 `_preload_backend()` 预热类型缓存后，并行 3 轮 **0 错误**、1.4 s vs 顺序 2.7 s，
因此改为尊重 `config.yaml` 的 `collect.parallel`（默认 true）。

## 6. 启动路径上的驱动安装（0.9.0）

PawnIO 安装器内嵌进 EXE（`assets/pawnio/PawnIO_setup.exe`，3.4MB），
在**采样线程**里执行 `ensure_installed()`，不阻塞首帧：

| 状态 | 耗时 |
|---|---|
| 已安装（`.sys` 在） | 一次注册表读，**< 1ms** |
| 未安装 | 解压 + `-install -silent` 实测约 **4s**（只发生一次，界面照常显示曲线） |
| 卸载残留（键在、`.sys` 不在） | 判为 `partial`，重新安装 |

安装完成后同一线程接着打开 LHM 会话，**不需要重启程序**。

## 7. 复测方法

```bash
# 运行时/刷新成本
python tools/bench_live_refresh.py out.json
# 风扇判定开销（纯计算 vs 真实帧）
python tools/bench_fan_pick.py
# 启动打点
echo startup_trace=1 > dist/debug.cfg && dist\HWInfo.exe   # 看 %TEMP%\hwinfo_startup_*.log
```
