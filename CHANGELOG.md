# Changelog

## [0.9.5] - 2026-12-24

### Fixed（pywin32 类型库缓存损坏导致全部 WMI 采集失败）

- **现场**：另一台电脑上总览报「采集错误（8）」，8 个采集器同时失败，报错都是
  `invalid load key, '\x00'.`；四张实时卡（psutil + LHM）正常。
- **根因**：pywin32 的 gencache 在 `import win32com.client` 时用 pickle 读
  `%TEMP%\gen_py\<版本>\dicts.dat`（`win32com/client/gencache.py::_LoadDicts`）。该缓存文件损坏
  （首字节变成 `0x00`，写入中断 / 掉电 / 清理工具清零都可能）时 import 直接抛
  `_pickle.UnpicklingError`，而 gencache 的 `__init__()` 只 catch `OSError`（走 `Rebuild()`）——
  于是 `import wmi` 失败，8 个采集线程各自重试各自报同一句，且报错是用户无法自行诊断的 pickle 术语。
- **修复**：`utils/wmi_helper.py` 新增 `import_wmi()`：import 失败**且失败点确实落在
  `win32com/client/gencache.py`**（看 traceback 最后一帧的源码文件名，不匹配错误文本）时，
  删掉那个**可再生**的 `dicts.dat` 并重试一次（gencache 发现文件不存在会自己 `Rebuild()` 重建 +
  `_SaveDicts()` 写回）；整个进程只试一次，其它 import 失败（缺依赖 / DLL 加载失败）原样抛出。
  重试仍失败时抛带**完整路径**的可执行文案 —— 各采集器现有的 `CollectorError` 会把它带进总览错误面板，
  **采集器与 `core/manager.py` 无需改动**。
- **性能**：正常路径只多一次函数调用（无额外 import、无额外 IO）。本机实测首轮 `get_wmi()`
  35.5~37.7ms（改动前 37.6~39.8ms，噪声范围内）；单次调用开销 `import wmi` 0.05µs →
  `import_wmi()` 0.08~0.10µs，每轮采集最多调用 8 次（每线程每命名空间一次），合计 < 1µs。
- **测试**：新增 `tests/test_wmi_helper.py::TestImportWmiSelfHeal`（6 项：正常路径不碰缓存、
  坏缓存自愈重试一次、其它 import 失败不误删、只自愈一次、重试仍失败给可执行文案、帧判定）；
  全量 **461 passed / 4 skipped**。
- **版本号**：`0.9.4` → `0.9.5`（`pyproject.toml` + `core/constants.py` 回退值）。

## [Unreleased] - 0.9.3 之后的体验修复（审查发现）

### Fixed（采样线程与会话生命周期 · 第三轮审查 TOP 2）

- **`run()` 现在有 try/finally**：无论怎么退出都会关会话。以前循环里抛异常会泄漏 `Computer`，
  300ms 后 `pump()` 再起一个线程 → **进程内两个 Computer**（LHM 非线程安全、驱动句柄不能双持），
  表现为温度/风扇永久读不到。
- **阻塞的 Open / 补开 memory 组之前先发一帧 psutil**（`live_cpu.py`）：以前是先阻塞再发帧，
  启动头几秒 CPU 占用曲线整段冻结（memory 组 Open 实测约 4.6s），注释却写着"曲线照常"。
- **连续 3 次读失败自动关会话 + 退避 5s 重开**：以前只清缓存不重开，一次瞬时故障（驱动忙 /
  句柄失效 / 热插拔）后卡片永久空白、界面还认为"传感器已就绪"，只能重启程序。
- **`sensor_error` 只在原因变化时发**：以前每次线程重启都会重复弹「需要管理员权限」。
- **新增 `utils/lhm/exclusive.py` 会话互斥闸门**：实时采样线程持有会话时 `hold()`、关闭时 `release()`；
  采集批次在**自己的线程里** `acquire(3s)` 等它让出——以前只靠"先发停止请求再起批次"的时序约定，
  手动刷新时最长约 1.1s 的重叠窗口里两个 Computer 同时持有驱动句柄。
- **`stop_live_cpu()` 返回"是否已收尾"**，关窗流程据此 `event.ignore()` + 轮询再等（最多约 10s）：
  以前等 3s 等不到就硬退，会带着运行中的 QThread 退出（线程可能卡在 4.6s 补开或 180s 驱动安装里）。
- `start_live_cpu()` / `pump()` 启动前先幂等关一次会话，避免异常退出留下的句柄变成第二个 Computer。

### Fixed（采集调度线程模型 · 第三轮审查 TOP 3）

- **并行采集不再用共享 `ThreadPoolExecutor`**：改为每轮为每个 collector 起一个 **daemon 线程 + `Future`**。
  旧实现有三个实测问题：`max_workers` 被首次调用永久固定（先采 2 个再采 4 个：1.12s，应约 0.5s）；
  线程非 daemon，一次 WMI 挂死会让进程在解释器退出时 join 卡住（实测 60s 仍存活）；
  超时后旧 worker 永久占用池容量，累积两次后所有刷新都排队超时。
- **顺序路径终于有单模块超时**（`collect.timeout` 以前在这条路径上静默失效，WMI 卡死 = 整轮卡死），
  并且每类跑完会 `cleanup_com()`（以前顺序路径不清理，进程退出时打印
  `Win32 exception occurred releasing IUnknown`）。
- 实测：4 个 0.3s 采集器并行 0.3x s（旧实现退化到 ~1.1s）；挂死采集器在整体超时内返回并标记
  「采集超时」，进程不再被拖住；顺序路径超时后继续采下一个模块。

### Changed（版本号）

- **版本号改回三段并升到 `0.9.4`**（`pyproject.toml` + `core/constants.py` 回退值）。
  `build/build.bat` 顶部加了提醒：**每次重新编译前必须先更新版本号**（两处都要改）。

### Changed（配置层 · 第三轮审查 TOP 1）

- **新增 `config/validate.py`（校验与取值强制转换的单一来源）**：
  `validate_config()` 把任意 YAML 解析结果收敛成安全的 dict（根不是映射 → 整份忽略；
  `display/output/collect/lhm/gui/fan_mapping` 不是映射 → 忽略该段；其它顶层键原样保留），
  `coerce_int/bool/choice` 负责取值时的类型与范围收敛。
- **坏配置不再让程序崩溃**：`config/settings.py` 与 `gui/prefs.py` 都走同一套校验。
  以前手改成标量/列表会抛 `AttributeError` / `TypeError`（GUI 是 `console=False`，表现为"双击没反应"），
  现在出问题的段落被忽略、问题记进 `Settings.warnings` / `prefs.config_problems()`。
- **取值有类型与范围**：`collect.timeout` 夹到 3~120、非法回 10（以前 `timeout: abc` 会让
  `TIMEOUT + GRACE` 抛 TypeError，0/负数会让整批立刻被判超时）；`collect.parallel` 严格布尔
  （以前 `parallel: "false"` 是 truthy，关不掉并行）；`output.color/unicode` 限定 auto/always/never。
- **`--config` 现在完全生效**：`core/manager.collect(settings=…)` 把配置实例透传给 `_lhm_batch`，
  `gui/worker.py` 也复用同一个实例——以前 `_lhm_batch` 自己 `new Settings()`，LHM 段
  （`enabled/groups/sensor_groups/memory_spd/fan_mapping`）全部被忽略。`--config` 指定的文件
  不存在或无法解析时，CLI 报错并以**退出码 2** 结束（以前静默回退默认）。
- **保存设置不再破坏手写配置**：`gui/prefs.save_all()` 一次读 → 合并 → 一次写，
  只替换 `display` / `gui` / `collect` 三个顶层块，**保留注释、其它段落与未知键**
  （以前是 4 个 setter 连调 = 4 读 4 写 + `sort_keys=True` 整文件重排，注释全丢）。
- **测试**：新增 `tests/test_config_validation.py`（32 项）；全量 **443 passed / 4 skipped**。

### Changed（版本号）

- **版本号加到四段：`0.9.3` → `0.9.3.1`**（`pyproject.toml`）。EXE 版本资源（`FileVersion` /
  `ProductVersion`）与左下角版本号、「关于」页都跟着变，方便区分这一版新打包的 EXE。
- **`core/constants.py` 的版本号不再只是硬编码**：改为 `pyproject.toml` → 包元数据 → 硬编码回退
  （`0.9.3.1`）。EXE 里既没有 pyproject.toml 也没有 dist-info，一定走回退值，所以回退值必须与
  pyproject 保持一致——以前两处各写一份，容易忘同步（用正则读 pyproject，兼容 Python 3.10）。

### Fixed（详情 / 设置 / 关于页背景变黑）

- **现象**：Fusion 样式下，除总览外的页面（详情 / 设置 / 关于）内容区背景是黑的（实测 `#1e1e1e`，
  即 Qt 默认调色板的 Window 色），卡片和标题栏正常。
- **根因**：样式表在窗口建好**之前**应用过一次；`apply_appearance` 里的「QSS 字符串没变就不重设」
  优化（性能 Top 2）让窗口建好之后**不再重新 polish**，滚动区视口保留了一份默认（深色）调色板。
  基线版本因为 `gui/app.py` 的密度默认值 `"comfortable"` 被 `set_density` 忽略、QSS 字符串恰好不同而
  触发了一次重设，所以没暴露；默认值改成 `"standard"`（且移除 zoom）后字符串完全一致，就暴露了。
- **修复**：
  - `apply_appearance(force=True)`：启动时**强制**再应用一次样式表（保存设置时仍走「没变就不重设」）；
  - `gui/theme.py` 给 `#categoryDetailPage` / `#settingsPage` / `#aboutPage` 及它们的滚动区、内容区
    显式上 `layer` 背景；三个页面的内容控件加 `WA_StyledBackground`（`detailContent` / `settingsContent` /
    `aboutContent`），不再依赖 polish 时机。
- **验证**（真实平台 + Fusion，与 `run_gui` 一致）：总览 / 处理器详情 / 存储详情 / 设置 / 关于
  内容区像素全部 `#ffffff`（修复前详情页 `#1e1e1e`）；「不预应用样式表」路径同样正常；
  测试 411 passed / 4 skipped。

### Removed（死代码清理 · 审查第 1 步）

- **删除 `gui/board.py`（1107 行）与 `tests/test_board.py`**：整套第二套自绘画板 UI 没有任何 GUI 入口引用
  （只有它自己的测试引用），是 UI 换代后没清理的遗留。
- **总览 4 个只写不读的实时字段**：`_live_fans` / `_live_sensor_degraded` / `_live_gpu_discrete` /
  `_live_disk_name`（声明 + `_LIVE_STATE_FIELDS` 搬运 + 赋值，从无读取）；
  采样侧的 `sensor_degraded` payload 键与 `_sensor_degraded` 判定一并删除。
  `fans` / `gpu_discrete` 的**生产**保留（`utils/lhm/fan_pick`、`tests/test_gpu_live.py` 仍在用）。
- **`gui/live_cpu.py::_live_groups`**：docstring 自承「仅供测试/诊断」，全仓无调用。
- **`CollectWorker.progress` 死信号**：emit 2 次、connect 0 次 → 删信号与两处 emit。
- **`MainWindow._enabled`**：赋值两次、从不读。
- **`gui/values.py`**：`get()` / `flat_rows()` / `pick_primary_gpu()` 全仓零调用
  （`flat_rows(hide_missing=…)` 本是「显示空值字段」开关的消费者，开关本身待处理）。
- **`gui/theme.py`**：`accent()` / `shadow_params()` 零调用；QSS 里没人用的 `#eyebrow` / `#link` 选择器；
  `line_strong` 不在调色板里却写三元表达式（`theme.py` 与 `components.py` 各一处）→ 统一用 `faint`。
- **`gui/icons.py`**：删掉全仓无引用的 `minus` 图标。
- **`gui/app.py`**：密度默认值 `"comfortable"` 不在 `theme.DENSITY` 里（`set_density` 静默忽略）→ 改 `"standard"`。
- 保留未删（仍有引用）：`zoom.scaled/scale_qss/ZOOM_STEP`（`tests/test_zoom.py` + `prototypes/`）、
  `icons.qfont/icon_size/rgba/qc/shadow` 与 `SANS/DISPLAY/MONO/W_BOLD`（`prototypes/` 在用）。
- 验证：全量测试 **415 passed / 4 skipped**（减少的 16 项即 `tests/test_board.py`）；
  离屏冒烟（实时帧 → 换密度重建 → `adopt_live_state` 无缺失字段 → 五个页面导航）通过；
  重新打包 `dist\HWInfo.exe`（58,129,487 字节）与 `dist\HWInfoCLI.exe`（58,028,671 字节），版本资源 0.9.3 仍在。

### Fixed（GUI 审查第 2~4 步）

**设置页**
- 删除「窗口置顶」「显示字段标签」两个**假开关**（连同 `prefs.GUI_DEFAULTS` 里的键）——
  前者没有任何代码消费，后者语义已不存在（详情页属性行恒显示字段名）。
- 「显示空值字段」接线到 `detail._property_rows`：渲染时读 `gui.show_empty`，空值以「—」显示。
- 删除设置页**内嵌的 AboutPage**（子导航 5 → 4 项）及其两个转发信号；关于页只在导航 / 「更多」菜单。
- 并行 / 超时说明改为**如实描述**：并行采集 CLI 与 GUI 共用；超时是并行整批兜底（另加 5 秒宽限），
  顺序采集不生效。
- 「保存」按钮恢复主按钮样式（去掉覆盖 `objectName` 的那行）。

**缩放**
- **整体移除 zoom 特性**：`theme.sp()` 去掉 zoom 因子、`app.py` / `main_window.py` / `prefs.py` 去掉 zoom 读写、
  删除 `gui/zoom.py` 与 `tests/test_zoom.py`。

**入口与状态同步**
- 「更多 → 重新采集全部类别」改为「重新采集已启用类别」；采集中按 F5 / Ctrl+R / 该菜单给状态栏提示。
- 「打开配置文件」在文件不存在时先复制内置 `config/default.yaml` 生成一份再打开。
- 采集中保存设置提示「设置已保存，将在当前采集结束后生效」；非采集中保存也在状态栏给一次
  「设置已保存」（设置页自己的提示会被页面重建吞掉）。
- 主板详情「实时传感器」改名「最近一次传感器读数（离开总览时）」——详情页不停采样，标题不再说谎。
- 关掉全部类别时详情页一并清空（补 `detail.clear_result()`）。
- 主题 / 密度重建时：采集线程的 `started_categories` / `category_done` 改连新页（原来静默丢给已删除对象），
  搜索词带到新页。

**误导显示**
- 存储卡：静态回落只在「从未收到实时帧」时允许，副标题固定标「静态分区占用」；
  实时说「未检测到存储传感器」之后不再被下一次渲染覆盖成百分比。
- 详情页警告**按类别过滤**：`CollectResult` 新增 `warning_entries`（带 `模块`），
  `warnings` 字符串列表形状不变（CLI 终端输出与 JSON 导出不变）。
- 无数据不再画成 0：新增 `values.fraction_or_none()`；详情页无数据时隐藏进度条；
  容量全缺时汇总显示「—」；未知显卡类型补「未知 N」；`field_value` 对空列表返回「—」（不再出「— %」）。
- 网卡「正在连接」不再算已连接（只认「已连接」）。

**样式 / 组件**
- `groupPanel` 改用 `setObjectName`（本地 QSS 是 ID 选择器，之前永远匹配不到）；删掉无 QSS 消费的
  `role="emptyCard"`。
- 命令栏 `retheme()` 按 `iconKey` 属性取图标（采集中文字变「采集中…」不再让图标变成「⋯」）。
- `MetricCard`：图表模式**显式忽略** `progress` / `progress_label`（加注释说明）；`set_data(progress=None)` 隐藏进度条。
- 详情页 Esc 先清搜索再返回；Ctrl+F 聚焦并全选。

**测试**：新增 `tests/test_detail_warnings.py`（4 项）；全量 **411 passed / 4 skipped**。

### Changed（界面）

- **左下角显示版本号**：导航栏最底部（红框位置）新增 `v0.9.3` 小字（`gui/shell.py::NavigationPane.version_label`，
  样式 `#navVersion`，`gui/theme.py` 加了对应 QSS）。版本号取 `core.constants.VERSION`，
  与 EXE 版本资源同源于 `pyproject.toml`。实测离屏：标签贴导航栏底部（距底 0px），
  测试 431 passed / 4 skipped。

### Changed（打包）

- **EXE 写入 Windows 版本资源**：新增 `build/win_version.py`（GUI / CLI 两个 spec 共用），
  版本号**从 `pyproject.toml` 读**，不再各抄一份。EXE 属性「详细信息」里现在有
  `FileVersion` / `ProductVersion`（`0.9.3`）、`FileDescription`
  （`HWInfo — Windows 硬件检测工具`）、`ProductName`、`InternalName`、`OriginalFilename`。
  `CompanyName` / `LegalCopyright` **留空**（没有可信来源，不编造署名）；
  需要时在 `build/win_version.py` 的 `EXTRA_STRINGS` 里补。
- **清掉构建残留**：两个 spec 的 `hiddenimports` 不再列已删除的 `collectors.monitor`。
- 已重新打包验证：`dist\HWInfo.exe`（58,132,346 字节）与 `dist\HWInfoCLI.exe`
  （58,029,829 字节）的 `VersionInfo` 均已读到上述字段；测试 431 passed / 4 skipped。

### Performance（静态采集瘦身 · 审查 Top 1）

- **存储分区映射改用 `MSFT_Partition`**（`collectors/storage.py`）：原来两条关联类查询本身只要
  15~21ms，但解析 `row.Dependent.DeviceID` / `row.Antecedent.DeviceID` 这类**对象引用**要
  282ms + 70ms，且重复解析不缓存。现在优先 `MSFT_Partition(DiskNumber, AccessPaths)`
  （实测 123ms），不可用或结果可疑（有盘符却一个都没匹配上）时回退关联类 → `associators()`。
  实测（同一环境 A/B）：`storage` 采集 **336.9ms → 157.3ms**。
- **网卡列表改投影查询**（`collectors/network.py::_query_adapters`）：只取用到的 10 个字段并
  带 `WHERE PhysicalAdapter=True`（实测全属性 480ms → 投影 303ms → 投影+过滤 226ms）。
- **`netsh` 只在真的需要时才跑**：原来无条件调用（实测 84ms 的子进程），现在只有存在
  「已连接的无线网卡」才调用。实测 `network` 采集 **444.4ms → 402.0ms**（有线-only 机器省得更多）。
- **存储的两个 WMI 查询也改投影**：`Win32_DiskDrive` 39ms → 10ms、`Win32_LogicalDisk` 79ms → 34ms。
- **整批采集（热）实测 682ms → 495.9ms**（中位，5 次；min 493.9 / max 520.4）。
  现在长杆是 `network`（批内 515ms），后续要再快得换更便宜的网卡数据源。

### Performance（界面线程去重复劳动 · 审查 Top 2）

- **外观没变时不再重设 QSS、不再重建页面**（`gui/main_window.py::apply_appearance`）：
  QSS 字符串与当前一致就跳过 `setStyleSheet`（相同字符串重设一次实测 29ms，
  真实事件循环里 120ms）；主题/密度/缩放都没变就跳过 `_build_pages()`。
  实测（离屏 A/B，同一环境）：保存设置 **103.8ms → 2.2ms**；外观真的变了仍然重建（49.5ms）。
- **总览类别卡片按内容缓存**（`gui/pages/overview.py::_cached_category_card` +
  `_GroupPanel.set_cards` 复用还在用的卡片）：内容签名（数据 / 采集中 / 搜索词）没变就复用卡片，
  只删除真正不要的。实测采集期 8 次 `update_category`：**161.1ms → 1.9ms**
  （只有 1 个类别变了时 1.1ms）；连续渲染 12 次控件数恒定 167，**无泄漏**。
- **搜索输入 150ms 防抖**（`gui/main_window.py::_on_search`）：连续输入不再每次按键都全量重建面板；
  清空（点 × / Esc）仍然**立即生效**。实测连续输入 10 次：**4.3ms（最大 17.6ms）→ 0.5ms**。


### Fixed（跨机器通用性 · Top 1：不显示假数据、不永久占位）

- **传感器掉线后卡片继续显示旧值**（唯一会主动显示假数据的问题）：采样线程的
  缓存原来「只在有值时覆盖」，驱动被停 / 外接盘拔出 / 节点报错后会一直显示几分钟前
  的温度与转速。现在：读取失败立即把传感器项清成 `None`；单帧读不到连续
  `STALE_SENSOR_FRAMES=2` 帧也清零；界面侧改成「键存在就赋值（含 None）」。
- **卡片永久停在「正在读取传感器…」**：显卡/存储在「已开传感器但本帧没有该硬件」时
  改为明确文案 `未检测到显卡` / `未检测到存储传感器`；采样线程报过错误（缺 psutil /
  传感器起不来）时，占位直接显示原因。
- **`psutil` 缺失时静默退出**：线程原来直接 `return` 不发任何信号，四张卡永远停在
  占位。现在发 `sensor_error`（`实时采样不可用：缺少 psutil`）。
- **首帧 CPU 占用是硬编码的 `0.0`**：改为一次 0.2s 的真实采样。

### Fixed（跨机器通用性 · Top 2：去掉厂商与命名假设）

- **CPU 温度/功耗只认死名字 `CPU Package`**：改为优先 `CPU Package`，否则在 cpu 类别
  下按 `Core (Tctl/Tdie)` / `Package Power` 等已知名、再退到第一个非阈值读数取值，
  并把命中的传感器名带进 payload；界面在不是 `CPU Package` 时如实标注来源
  （如 `61 °C（Core (Tctl/Tdie)）`）。阈值类（Warning/Critical/Limit）一律过滤。
- **AMD 芯片组被贴成 Intel**：新增 `utils/chipset.py`，只认已知型号表、按厂商给出
  结论，扫不到就返回「未知」——不再把 `B450` / `X370` / `X870` 输出成 `Intel B450`。
  `collectors/motherboard.py` 与 `gui/pages/detail.py` 共用同一套规则。
- **显卡分类关键词没做归一化**：`Intel(R) Arc(TM) A770` / `AMD Radeon(TM) RX 7900 XTX`
  因 `(TM)` 匹配不上 → 「未知」，而不带标记的 `Intel Arc A380` 会被误判成核显。
  现在先去掉商标标记再匹配，并区分「Arc + 型号数字 = 独显」「Arc Graphics = 核显」。
- **GPU 选卡只看传感器存在、不看有没有值**：改成「有值才加分」，选中的卡整块读不到时
  退到下一块能读到的卡（原来会把可读的核显丢掉、显示「传感器不可读」）。
- **存储选盘用双向子串，两块同型号盘会误配**：改为「归一化完全相等 → 互相包含 →
  用总容量二次确认（±5%）→ 仍多个则标 `ambiguous`」，并在返回值里给
  `matched` / `ambiguous`；界面据此标注 `非系统盘` / `同型号第 1 块`，
  不再让用户把别的盘当成系统盘。
- **风扇 `only_one` 档可能把机箱风扇/水泵当成 CPU 风扇**：只有一路在转时不再写进
  CPU 卡片（仍列在主板传感器列表里）。

### Added

- `tests/test_portability_fixes.py`（24 项）：芯片组厂商安全、显卡归一化分类、
  GPU 可读性回退、存储选盘四种情形、CPU 传感器兜底与阈值过滤、掉线清零、
  卡片三态文案、非系统盘标注。

测试：**425 passed / 4 skipped**。

### Fixed

- **保存设置后四张实时卡永久失效**（审查发现）：`_build_pages()` 重建页面时
  `deleteLater()` 旧 `OverviewPage`，而实时信号只在首次连接并被 `_live_connected`
  守卫，重建后不重连 → 采样线程继续往已删除的页面发信号，新页面永远停在占位。
  现在重建时先断开旧页信号、重连到新页，并用 `OverviewPage.adopt_live_state()`
  接管旧页的读数与曲线（曲线不再清零）。
- **搜索框清空后过滤不解除**：`_on_search()` 缺 `else` 分支，点 × 或按 Esc 清空后
  总览仍停在「未找到匹配内容」，看起来像数据丢了。
- **切页 / 刷新 / 关窗在 GUI 线程同步等采样线程**：`stop_live_cpu()` 原来
  `wait(8000)`，界面会冻结（线程卡在补开 memory 组时可达数秒）。现在 stop 只发
  中断请求、不阻塞；「想运行但还在收尾」由 `live_cpu.pump()`（GUI 线程 300ms 定时）
  在线程真正结束后拉起；只有进程退出才 `stop_live_cpu(wait_ms=3000)`。
  实测切页耗时 3ms → 2ms（不再随线程状态波动）。
- **`_sync_live_cpu` 不检查 `_closing`**：关窗期间采集结束会把采样线程重新拉起来，
  退出时多阻塞一次。
- **导出 / 复制 / 关窗提示看不见**：状态栏被 `statusBar().hide()` 隐藏，但三处
  反馈仍用 `showMessage`。改为 `_flash_status()`：需要时临时显示状态栏、几秒后自动收起。

### Changed

- 文档与代码口径对齐：README（8 大类 / 8 个采集模块 / 388 用例 / 去掉 `monitor`）、
  仓库根 `config.yaml` 残留的 `monitor: true`、`docs/overview-live-cards.md`
  卡片表、`docs/需求文档.md` 与 `docs/后端优化计划.md` 的「GUI 固定顺序采集」
  （现在尊重 `collect.parallel`，默认并行）、`docs/设计文档.md` §9.5/§9.6 标注为
  历史方案、CHANGELOG 里与新行为矛盾的旧 Performance 段、`config/default.yaml`
  与 `gui/live_cpu.py` 的过期注释、`utils/lhm/storage_live.py` 的模块说明。

### Added

- `tests/test_startup_fixes.py`（14 项）：重建重连与状态接管、搜索清空、非阻塞启停与
  `pump`、首轮采集 `lhm_sensors=False`、重开逐级降级、显示器移除护栏（注册表 / 配置 /
  CLI 帮助）、存储静态兜底与双曲线等长。

测试：**401 passed / 4 skipped**。

## [0.9.3] - 2026-12-11

### Removed

- **彻底移除「显示器」类别**（采集 + 显示 + 配置）：
  - 删除 `collectors/monitor.py` 与其在 `collectors/__init__.py` 的注册；
  - 删除只有显示器在用的 `utils/wmi_helper.get_wmi_root()`（`root\wmi` EDID 查询）；
  - `core/constants.py` 的排序权重 / 类别名 / brief 字段、`gui/shell.py` 导航项、
    `gui/values.py` 列表字段、`gui/board.py` 分类与分组块、`gui/pages/overview.py`
    与 `gui/pages/detail.py` 的显示器分支、`gui/pages/settings.py` 采集类别开关、
    `cli/app.py` 帮助文本、`config/default.yaml` 的 `display.monitor` 全部清掉；
  - 保留 `gui/icons.py` 的 `monitor` **图标**——设置页「外观」导航项在用它，
    它是图标名不是类别。
  - 采集类别从 9 类变 8 类；README、`docs/需求文档.md`、`docs/设计文档.md`、
    `docs/后端优化计划.md`、`docs/GUI设计规范-Windows11.md` 已同步清理显示器内容；
    `docs/overview-live-cards.md` 补了显卡/存储实时卡片一节。

### Performance

- **传感器读数不再等整轮静态采集**（原来要等 3~4 秒采集结束才开 LHM，5~10 秒才出齐）：
  - 启动时**立刻**开实时传感器会话，静态采集的 LHM 批次改为
    `lhm_sensors=False`（只读 SMBIOS、不碰驱动句柄），两个 Computer 可以共存；
  - 手动「刷新」仍走"停实时 + 带传感器采集"，保证静态数据完整。
  - 离屏实测（非管理员环境）：`sensors_ready` 与显卡读数在 **0.87 秒**就到
    （之前要等采集结束）。DIMM 温度仍需补开 memory 组（DIMM SPD Open 约 4.6s），
    属于硬件开销，会晚几秒出现。

### Changed

- **四张指标卡首屏不再显示静态文本**：显卡卡不再先显示「11.0 GB · NVIDIA … 独显」、
  存储卡不再先显示「1.59 TB · 3 块磁盘 · 已用 …」，读数没到之前统一显示
  `—` / 「正在读取传感器…」，到了就直接是传感器信息（0.9.4）。
  副标题在**还没收到过任何传感器读数**时也显示「正在读取传感器…」，
  不再一上来就写「温度传感器不可读」误导人。
- **左侧导航栏再收窄一档**：`184px → 148px`（`gui/shell.py`）。
  下限来自 QSS：列表内边距 6 + 条目左右内边距 12×2 + 图标 18 + 文字，
  四个汉字的「操作系统」约 106px，148 仍有余量；离屏渲染确认文字未被截断。
- **默认打开宽度缩小四分之一**：`1440 → 1080`（`gui/main_window.py`
  的 `_apply_default_geometry()`），高度不变（900）。仍受可用工作区约束：
  `min(1080, max(960, 可用宽 - 80))`，窄屏不会超出屏幕。
- **指标卡永远一行四列**（窗口拉到最小 960×640 也不折行）：
  - `ResponsiveGrid` 新增 `fixed_columns` 参数（`gui/components.py`），给了就固定列数，
    宽度再窄也不折行；`min_item_width` 在该模式下不参与列数计算。
  - `gui/pages/overview.py` 的指标卡栅格改用 `fixed_columns=4`。
  - `MetricCard` 最小宽 `sp(190)` → `sp(160)`：窗口最小宽 960 时内容区实测 764px，
    单卡只有 `(764 - 3×12) / 4 ≈ 182px`，最小宽超过它卡片会被挤出可视区。
  - 实测（真实文案）：960 → 四列、卡宽 182；1080 → 212；1440 → 302。
    卡片内部布局最小高度 88~113px < 固定高 152px，**不会裁切**，窄宽下文字折行。

### Fixed

- **存储卡温度没进右上角、曲线两条线错位**（0.9.4）：`MetricCard._meta_in_header`
  的条件只认 `chart`，双曲线卡片（`dual_chart`）被判成"普通卡片"，温度掉到数值
  下面；现在条件带上 `dual_chart`。另外读 / 写历史**必须等长**（读不到补 0），
  否则两条线横坐标错位、看着像"另一条没数据"；`DualSparkline` 也改成按较短的
  序列对齐右端，并把图例挪到曲线区上方不压线。
- **存储卡片上方飘出一个独立小窗口**（0.9.4 引入）：`MetricCard` 的
  `progress_label` 创建时没有父控件，双曲线卡片不走进度条分支、它又没被加进
  布局，于是 `set_data(progress_label=...)` 一 `show()` 就成了**独立顶层窗口**。
  现在创建时 `setParent(self)`，并且双曲线卡片不再显示它。新增回归测试。
- **补开 memory/storage 组失败会让 CPU/GPU 的温度风扇一起消失**：
  `_reopen_with_memory()` 原来重开失败就把 `_session` 留成 `None`，所有实时
  读数全灭。现在**逐级降级**重开（全部组 → memory → storage → 基础组），
  任何一级成功就继续用；首帧会话也不再带 `storage`（避免它拖慢或搞挂 Open）。
- **点「刷新」后处理器/内存卡片一直「暂无数据」**（0.9.3 引入的竞态）：
  刷新时采样线程会被 `stop()`，但它可能正卡在「补开 memory 组」里
  （DIMM SPD Open 约 4.6s），而 `stop()` 原来只等 3 秒 → 线程没真正结束，
  采集完成后的 `start()` 被 Qt **静默忽略** → 之后再没有实时采样，卡片停在
  「暂无数据」。修法三处：
  - `stop()` 等待上限 3s → 8s；`start_live_cpu()` 在「已被要求停止但仍在运行」
    时先 `wait()` 到真正结束再 `start()`；
  - `_reopen_with_memory()` 开头检查中断标志，已在收尾就不再开新 Computer；
  - `MainWindow` 在采集结束后 1.2 秒做一次幂等补启动（`_ensure_live_running`），
    并在 `closeEvent` 里置 `_closing`，防止延时回调把关窗后的线程拉起来。
- **总览 CPU 卡片不显示风扇转速**：按类别刷新时只 `Update()` 命中的父节点，
  **没有更新它的子硬件** —— 主板下的 SuperIO（风扇转速 / SuperIO 温度）正是子硬件，
  于是转速一直是旧值，`fan_pick` 的波动判定永远得不出结论（CV 恒为 0）。
  现在 `refresh_hardware()` 选中节点后会递归 `Update()` 整棵子树并作废其骨架缓存。
  新增回归测试（回退修复即失败）。
- **总览内存卡片不显示 DIMM 温度**：0.8.0 为了首帧速度把 `lhm.memory_spd`
  默认关掉了，内存卡副标题按设计留空（README 却仍在宣传 DIMM 温度）。
  现在默认 `true`，并且**采样线程先只开 `cpu + motherboard` 出首帧温度，
  首帧之后才补开 `memory` 组**（DIMM SPD Open 约 4.6s）——首帧速度不受影响，
  内存温度几秒后出现。设 `memory_spd: false` 才是彻底不开。

### Added

- **存储卡片改成实时**（新模块 `utils/lhm/storage_live.py`）：
  - 大数字 = 这块盘的**空间占用率**（`Load` / `Used Space`），与其他三张卡的
    「占用%」语义一致；LHM 读不到时用静态采集里 C: 盘分区的已用/总计兜底；
  - 底部**读 / 写双曲线**（`Throughput` / `Read Rate` 与 `Write Rate`），共用一个
    自适应纵轴（取两条曲线的最大值），读用强调色、写用警示色，右上角带
    `读` / `写` 图例（新组件 `DualSparkline`）；
  - 右上角**只显示温度**（`Temperature` / `Composite Temperature`，缺失退到第一个
    非阈值温度）—— **过滤 `Warning` / `Critical Temperature` 阈值**，否则会冒出
    81 °C / 84 °C 这种假温度；不显示盘符 / 卷标 / 型号；
  - 多块盘时**只显示 C: 所在物理盘**：用静态采集里「分区含 `C:` 的那块盘的型号」
    去匹配 LHM 存储节点名；匹配不上退到第一块有读写速率的盘；
  - 采样节奏单独放慢（`STORAGE_MAX_AGE_S = 6.0`）：存储的 `Accept` 是几类里
    最贵的（机械盘实测 144.7ms），超过 6 秒才真 Accept 一次，其余帧只读缓存值。
  - 新增 `tests/test_storage_live.py`（11 项）。
- **显卡卡片改成与处理器/内存同一套实时样式**（`utils/lhm/gpu_live.py` 新模块）：
  - 大数字 = 显卡占用率（`Load` / `GPU Core`），底部 60 点占用曲线；
  - 右上角 = `46 °C · 1300 RPM · 显存 32%`（温度取 `GPU Core`，缺失退 `GPU Hot Spot`；
    风扇把 `GPU Fan N` 求和，0 RPM 照实显示；显存百分比取 `Load` / `GPU Memory`，
    缺失时用 `SmallData` 的 Used / Total 算）；
  - **选哪一块显卡（独显优先）**：按分数挑节点 —— 自带显存
    （`SmallData` / `GPU Memory Total`）+3、有 `Load` / `GPU Core` +2、
    有 `Fan` 传感器 +1，同分取第一块。有独显就显示独显；
  - **没有独显时退而求其次显示核显**：核显没有 `GPU Core` 负载，占用取
    `Load` / `D3D 3D`，并在结果里标 `load_source="d3d"` —— 界面右上角会写
    「3D 负载」，**不把它冒充成整卡占用率**；核显没有风扇/显存百分比就不显示。
    连 D3D 都没有时卡片停在占位（`—` / 「正在读取传感器…」），不显示静态的显存容量。
  - 采样线程的会话组与 `LIVE_CATEGORIES` 加上 `gpu`（代价：Accept 帧多约 90ms，
    每 3 秒一次）。
  - 新增 `tests/test_gpu_live.py`（12 项）。
- `fan_pick` 新增一档判据：固件自己把那一路叫 `CPU Fan` / 含 `CPU` 时直接采纳
  （`confidence="name"`），排在配置覆盖之后、波动判定之前；两路都带 `CPU`
  则不采纳，交给后面的判据。
- 内存卡右上角的温度**按通道标注**：`A 33.0 °C · B 31.8 °C`。
  `extract_dimm_temps()` 现在带上 DIMM 序号与节点名；界面优先用静态采集里
  每根内存条的插槽名（`DIMM_A1` → 通道 A）按顺序配对。**顺序配对是约定不是
  硬件事实**，所以只有「静态条数 = 实时温度条数、且每根都有插槽名」时才用通道；
  任何对不上的情况（混合有/无热敏电阻、某根读不出值、静态数据还没到）一律标
  **LHM 自己的编号** `DIMM #2 31.8 °C` —— 编号是硬件事实，不会标错。

### Performance

- 传感器提速的完整说明见本条目开头的 **Performance** 一节（启动立刻开传感器，
  首轮静态采集用 `lhm_sensors=False`）。此处不再重复旧行为。

## [0.9.2] - 2026-12-11

0.9.1 复查后的一轮修正：3 个真 bug + 若干小问题，文档同步。

### Fixed

- **快速刷新会把 `min` / `max` 冻死在第一次完整 dump 的值**。
  `refresh_hardware()` 真做 `Accept`（`hw.Update()`）之后，传感器的 Min/Max
  会被驱动改写，但骨架缓存（`_sensor_meta`）没有作废，快速路径只替换
  `value`，于是 min/max 永远是首次 dump 的旧值。现在 Accept 之后会作废
  对应硬件的骨架缓存，下一帧重建。GUI 目前不显示 min/max，影响的是导出
  JSON 与以后要加的「最低/最高」展示。
- **骨架缓存校验比文档写的弱**：docstring 说按「数量 + 首尾名字」校验，
  实际只比数量。传感器同数量但重排/改名时，会把 A 的值安到 B 的名字上。
  现在补上首尾传感器名字校验。
- **热插拔进来的硬件永远不会被 Accept**：`_target_age_s()` 只统计已经有
  时间戳的硬件，没时间戳的（新出现的）被跳过，最后还可能落到「别的硬件
  都很新」的兜底值上，于是这根新硬件一直读着从没采过的值。现在没有时间戳
  的命中项直接判为「必须先刷新」；一个都没命中（该类别没开）则返回 0，不做
  无谓的 Accept。
- **`pawnio_running()` 名不副实**：只看 `Start != 4` 且 `.sys` 在，不查服务
  是否真的在运行。而 PawnIO 默认是 `Start=3` 按需启动，装好但服务还没被
  LHM 加载时旧实现会误报「正在运行」，界面于是把读不到温度说成
  「温度传感器不可读」，而不是「温度需启动 PawnIO 驱动」。现在用
  `advapi32.QueryServiceStatus` 查真实状态（ctypes，**不启动子进程**）。
- **注册表键存在但没有 `ImagePath` 时被当成「已安装」**：与 0.9.0 修的
  「卸载残留被误判为已安装」是同一类问题，只是换了个分支；此时会跳过安装，
  温度永远读不到。现在按未安装处理，交给安装器幂等重装。
- **`ensure_installed()` 把「已装但服务没在跑」判成 `disabled`**：
  按需启动的驱动此刻没加载是正常的，不该报「被禁用」更不该重装。
  现在用 `service_disabled()`（`Start=4`）区分。
- **安装器的临时目录清不干净**：`os.remove` + `os.rmdir` 遇到安装器留下的
  子目录就失败，会残留 3.4MB。改用 `shutil.rmtree`。

### Changed

- `driver_status.diagnostics()` 新增 `pawnio_service_disabled` /
  `pawnio_service_state`（导出 JSON 与 `--debug` 可见，远程排查更准）。
- `install_state()` 不再是死代码：`ensure_installed()` 用它识别
  「卸载残留（`partial`）」并记日志。
- `fan_pick.fan_rows()` 标签规则收紧：只有以 `Fan` 开头的裸通道名才补成
  「风扇 #N」，`CPU Fan` / `GPU Fan` 这类固件已给语义的名字原样保留
  （旧实现会显示成别扭的「风扇 CPU」）。
- `FanPicker` 的转速历史按「节点 + 通道名」区分：多块 SuperIO 出现同名通道
  （两块芯片都有 `Fan #1`）时不再串进同一条历史互相污染波动判定。
- 采样线程里 `Settings()` 只实例化一次（`Settings()` 每次都会重读两个 YAML，
  原来 `_live_groups()` / `_build_picker()` 各 new 一次）；风扇提示原因
  （注册表 + SCM 查询）缓存 10 秒。
- 删除死代码 `loader._setup_bundled_coreclr()`；`loader` 模块 docstring
  第 1 条从「必须走 coreclr」改为「默认 netfx」；`_prefer_lowest()` 的
  docstring 补上已知局限（没有匹配 TFM 时仍返回最低版本，可能与资产不兼容）。

### Tests

- 新增 `tests/test_lhm_fast_refresh.py`（6 项）：骨架缓存字段一致性、
  Accept 后 min/max 必须更新（**回退修复即失败**）、名字/数量变化退回完整
  dump、`_target_age_s` 的两个边界。
- `tests/test_driver_status.py` 扩到 15 项：服务真实状态语义、无 ImagePath
  判未安装、`\SystemRoot\` 前缀展开、诊断字段。
- `tests/test_driver_install.py` 新增「已装但服务未启动 → `already`」。
- 全量：**357 passed / 4 skipped**（0.9.1 为 340 / 4）。

### Docs

- `docs/lhm-performance.md`：骨架缓存一节改为如实描述（min/max 在 Accept
  后重建，且**现在真的有测试**）；`refresh_values_for` 的口径统一为
  「命中 max_age 的那一帧才 Accept」。
- `utils/lhm/runtimes/README.md`：驱动一节改为「EXE 内嵌安装器自动装」；
  修正「可选 DLL」与「踩过的坑」自相矛盾的表述。
- `README.md`：打包体积统一为约 60 MB（57 MB + 3.4 MB 安装器）。
- `docs/lhm-integration.md`：版本时间线补 0.9.2；驱动排查表补「服务未运行」。

## [0.9.1] - 2026-12-11

### Changed

- **总览「主板」卡片加上 BIOS 出厂日期**：`BIOS 5.19（2022-06-17）`。
  日期来自 `Win32_BIOS.ReleaseDate`（采集层一直在采，只是总览没展示），
  查「固件要不要更新」时最常看的就是它。主板详情页原本就有这一行。
- 同一行不再显示「UEFI 支持」：Win10/11 机器几乎全是 UEFI，属于冗余信息；
  而右列卡片只有约 330px，三个字段会被挤成三行。改为**只在传统 BIOS 下**
  提示「传统 BIOS」—— 那才是需要用户注意的异常情况。


## [0.9.0] - 2026-12-11

### Added

- **PawnIO 驱动随 EXE 分发，首次启动静默安装 —— 用户不需要单独装任何东西**。
  - 内嵌官方安装器 `assets/pawnio/PawnIO_setup.exe`（3.4MB，v2.2.0），
    许可证明文允许「原样分发（unmodified）」。
  - `utils/lhm/driver_install.py`：检测 → 解压到临时目录 → `-install -silent`
    → 校验注册表与 `.sys` 是否存在；使用 `subprocess_safe` 调用（不闪控制台）。
    安装器 SHA256 固定为 `1F519A22…3032`，**哈希不符拒绝执行**。
  - 在采样线程里执行（不阻塞首帧），安装完成后同一线程直接打开 LHM 会话，
    温度/风扇/DIMM 立刻可用，**不需要重启程序**。
  - CLI 版同样会尝试安装（普通权限下失败则静默跳过）。
  - EXE 57.3 → **60.0 MB**（+3.4MB），启动无额外开销（只有缺驱动时才执行）。

### Fixed

- **卸载残留会被误判为“已安装”**。实测 `PawnIO_setup.exe -uninstall -silent`
  返回 0，但注册表键 `Services\PawnIO` **不会删掉**，`Program Files\PawnIO\PawnIOLib.dll`
  也可能留下；只看注册表就会跳过安装，温度永远读不到。
  现在 `driver_status.pawnio_installed()` 要求 **ImagePath 指向的 .sys 真实存在**，
  并新增 `install_state()`（`absent` / `partial` / `installed`）；
  安装器返回 `183 (ERROR_ALREADY_EXISTS)` 时也要 `.sys` 在才算“已安装”。

### Verified（端到端实测）

1. 完全卸载驱动（删服务 + 删 DriverStore + 删 Program Files）；
2. 运行打包后的 EXE（探针版，同一套代码）→ `state=absent` →
   自动解压并静默安装 → `ensure=installed`；
3. 同一进程随后读到 **CPU 45 °C / 23.0 W / 5 路风扇**，无需重启。


## [0.8.1] - 2026-12-11

修的是**另一台机器**（MAG B660M + i5-13600K）上看到的两处错误提示：
处理器卡片只有 `0 W`、内存卡片写「内存温度需管理员权限」。

### Fixed

- **CPU 只显示 `0 W`、没有温度/风扇**。LHM 在没装 **PawnIO 内核驱动**的
  机器上仍能加载，但温度/功耗这类 MSR/SMBus 传感器读不到（或读出 0）。
  界面之前只用“有哪些值”拼提示，于是只剩一个孤零零的 `0 W`，看不出原因。
  现在：
  - 新增 `utils/lhm/driver_status.py`：用**注册表**判断 PawnIO 是否安装/启用
    （不跑子进程，不拖慢启动），给出具体原因：
    「温度需 PawnIO 驱动」/「温度需启动 PawnIO 驱动」/「温度传感器不可读」；
  - 没有温度时提示会体现在副标题：`0 W · 温度需 PawnIO 驱动`；
    非管理员时仍显示「需管理员权限」；
  - 导出 JSON 新增 `sensor_diagnostics`（pawnio_installed / pawnio_running /
    dotnet_runtime），方便远程排查。
- **内存卡片谎报「内存温度需管理员权限」**。根因：默认配置下实时采样
  **不读 SPD**（`lhm.memory_spd=false`，为了省 4.6 秒），于是
  `dimm_count=0`，旧逻辑把“没采”当成了“没权限”。
  现在把三种“没有温度”分开：

  | 情况 | 显示 |
  |---|---|
  | 没采 SPD（默认） | 留空 |
  | 采到了但一根内存条都没读到 | 「内存条信息需管理员权限」/「未读到内存 SPD」 |
  | 有 DIMM 温度条目但值读不出 | 「内存温度需管理员权限」/「内存温度不可读（需 PawnIO 驱动）」 |
  | 读到了内存条但没有热敏电阻 | 「内存条无温度传感器」 |

  为此采样载荷新增 `mem_spd_sampled` / `mem_temp_expected` / `is_admin` /
  `sensor_degraded` / `sensor_hint`，`LhmSession` 新增只读属性 `sensor_groups`。
- `memory_info.has_dimm_temperature_sensor()`：区分“没有传感器”与“传感器读不出值”。

### Note

- 实测确认：用 **net472 资产 + 自带 .NET 10（coreclr）** 会报
  `Method not found: Mutex..ctor(Boolean, String, Boolean ByRef, MutexSecurity)`
  —— 这个重载在 .NET Core 5+ 已移除。所以**运行时与资产必须成对**：
  net472 → .NET Framework（默认），net10.0 → coreclr。


## [0.8.0] - 2026-12-11

本次主题：**换回 Windows 自带的 .NET Framework 4.8，并把启动与传感器读取提速**。

### Changed：运行时改为 .NET Framework（0.7.0 完成，本节补齐文档）

- LHM 改用 **net472 资产**，pythonnet 走 **netfx** 加载器。
  .NET Framework 4.8 是 Win10/11 系统组件 → **用户机器零安装，EXE 不内嵌运行时**。
- EXE 96.1MB → **57MB**；`import clr` 0.43s、`Computer.Open()` 0.48s。
- 传感器数量与 coreclr 完全一致（管理员）：cpu 35/35、gpu 35/35、主板 22/19、
  内存 42/42、存储 30/26。
- coreclr 降为可选回退（`HWINFO_DOTNET_RUNTIME=coreclr` + `HWINFO_BUNDLE_DOTNET=1`）。

### Performance

| 优化项 | 之前 | 之后 | 说明 |
|---|---|---|---|
| 窗口首次出现 | 4.05s | **3.69s** | 设置页/关于页改为懒加载 |
| 主窗口构建（打点 0.8.0） | 1271ms | **1207ms** | 同上；其中设置页构造 268ms、关于页 26ms 首屏根本用不到 |
| 采集总耗时 | 5.77s | **~1.6s** | GUI 不再强制顺序采集，改按 `collect.parallel` |
| 实时传感器刷新 | 62~81ms/帧 | **6~7ms/帧** | 只读缓存值 + 只刷 CPU/主板/内存 |
| 首帧 CPU 温度 | 4.6s+ | **0.97s** | 实时采样默认不再开 `memory`（SPD）组 |

- **低开销刷新**：新增 `LhmSession.refresh_values()` / `refresh_values_for()`。
  `Accept`（让驱动重新采样）实测 60~110ms，而**读取传感器值只需 2.4ms**。
  新增骨架缓存（硬件 Identifier → 传感器静态字段），每帧只重读 `Value`，
  99 个传感器从 12ms 降到 4ms，字段与完整 dump 一致。
- **按硬件刷新**：`Accept` 的成本几乎全在 CPU 频率/温度（54~74ms）、
  显卡（91.7ms）、机械硬盘 SMART（144.7ms）。实时监控只刷
  `cpu/motherboard/memory`，跳掉显卡与存储。
- **采集并行度**：GUI 原写死 `parallel=False`（担心 win32com 首次属性访问
  并发互等）。实测 `_preload_backend()` 预热后并行 3 轮 **0 错误**、
  1.4s vs 顺序 2.7s，改为尊重 `config.yaml` 的 `collect.parallel`。
- **启动诊断打点**：`startup_trace` 在窗口构建各阶段加了细粒度标记，
  方便后续继续优化（`debug.cfg` 里 `startup_trace=1` 开启）。

### Fixed

- 内存卡片在默认配置（`lhm.memory_spd=false`，不采 SPD）下不再谎报
  「内存温度需管理员权限」，副标题留空。
- `dist/config.yaml`（老版本自动生成）缺 `lhm` 段 → 程序内设置页无论怎么改
  都被它覆盖回默认。现已补全为标准格式。


## [0.7.0] - 2026-12-11

### Changed

- **不再依赖 .NET 10，也不再内嵌运行时**：LHM 换成 **net472 资产**，
  pythonnet 走 **netfx（.NET Framework 4.x）** 加载器。.NET Framework 4.8 是
  Windows 10/11 的系统组件，所以**用户机器什么都不用装，EXE 也回到 57MB**。
  - 体积：96.1MB → **56.9MB**
  - 启动首帧：5.0~6.0s → **3.65 / 3.99 / 4.10s（均 3.99s，实测 3 次）**
  - 加载速度：`import clr` 0.43s、`Computer.Open()` 0.48s（coreclr 分别约 0.5s / 0.7s）
  - 传感器数量**完全一致**（管理员）：cpu 35/35、gpu 35/35、主板 22/19、
    内存 42/42、存储 30/26
- `utils/lhm/runtimes/` 全套换成 net472 资产，并补齐 `System.Memory` /
  `System.Runtime.CompilerServices.Unsafe` / `System.Numerics.Vectors` / 访问控制类程序集。
- coreclr 改为**可选回退**：设 `HWINFO_DOTNET_RUNTIME=coreclr` 才走，
  需要时再用 `HWINFO_BUNDLE_DOTNET=1` 把 .NET 10 内嵌进 EXE。

### Fixed

- net472 迁移过程中踩到的三个 `TypeLoadException` / `FileNotFoundException`
  （缺 Unsafe / Numerics.Vectors、误用 net10 的 DiskInfoToolkit）已在
  `runtimes/README.md` 写明。


## [0.6.0] - 2026-12-11

### Added

- **单个 EXE 自带 .NET 运行时，用户机器不需要安装任何 .NET 或其它软件**。
  之前 LHM 依赖系统的 .NET 10；没装的机器上 CPU/内存卡片显示
  「pythonnet 不可用: Failed to create a .NET runtime (coreclr)」。
  现在 `build/hwinfo.spec` 把 `build/dotnet-bundle/`（.NET 10 控制台运行时，
  约 93MB）打进单文件 EXE，`loader.py` 启动时发现它就把 `DOTNET_ROOT`
  指过去，**不碰系统安装、不调 `dotnet` CLI**。
  实测：把 `C:\Program Files\dotnet` 整体改名（模拟从未装过 .NET），
  EXE 仍正常启动并读到 CPU 29 / GPU 35 / 主板 / 存储 26 个传感器。
- `tools/make_dotnet_bundle.py`：从 NuGet 拉 `Microsoft.NETCore.App.Runtime.win-x64`
  并组装成 hostfxr 认的目录结构（`host/fxr/<ver>` + `shared/Microsoft.NETCore.App/<ver>`）。
  最新 LTS 可用 `--version` 指定。

### Changed

- 运行时选择分两档：**自带运行时优先**（`bundled_dotnet_root()`），
  没有才扫系统已装运行时，且按 LHM DLL 的 TFM 选最低匹配主版本。
- EXE 体积 56.9MB → **96.1MB**（增加 39MB：自带 .NET 运行时压缩后）。
  启动首帧 4.8~5.4 秒（多解压一个运行时，比 0.5.x 慢约 0.5~1 秒）。
- 只用 `Microsoft.NETCore.App`（不包 WindowsDesktop），实测 LHM 不需要 WPF/WinForms。


## [0.5.1] - 2026-12-11

### Fixed

- **其他电脑上 LHM 加载失败，CPU / 内存卡片刷满“pythonnet 不可用: Failed to
  create a .NET runtime (coreclr) using the parameters {}”**。根因不在 LHM，而在
  .NET 运行时的**版本选择**：旧代码只设了 `PYTHONNET_RUNTIME=coreclr`，pythonnet
  内部调 `clr_loader.get_coreclr()` 不指定版本，clr_loader 会**取已装运行时里
  版本最高的那个**去写 runtimeconfig。开发机同时装了 .NET 10 与 8，于是“最高”
  选到 10；换到只装了 .NET 8 的机器（如 MAG B660M 那台），10 不存在，直接失败。
  现在 `utils/lhm/loader.py` 先按 LHM DLL 的真实 TFM（net10 → net9 → net8）
  选**最低的匹配主版本**，写入 `PYTHONNET_CORECLR_RUNTIME_VERSION`，
  不再依赖“最高版本”；运行时列表为空或选不到时才回退到旧行为。
- **共享 .NET 目录里有解析不了的版本目录时整条加载链崩掉**（人为改名备份
  `_10.0.16_off` 之类会让 `version_info` 抛 `ValueError`）。现在会过滤掉这些
  坏目录，正常运行时一个不少。
- 内存卡片文案：SPD 读到内存条但没温度传感器时显示「内存条无温度传感器」
  而不是「内存温度需管理员权限」（已在 0.4.1，此次一并文档）。

### Changed

- `LiveCpuWorker` 的 payload 增加 `fan_name` / `fan_confidence` / `fans` /
  `board_rows`；`fan` 改为“判定出的 CPU 风扇转速”（判不出就是 `None`）。
- `Settings.fan_mapping()` 与 `config.yml` 里的 `fan_mapping` 注释示例（默认不启用）。

### Verified

- 模拟对照机（临时把 .NET 10 目录改名，只留 8.0.34）：旧代码报
  `Failed to create a .NET runtime (coreclr) using the parameters {}`，
  新代码 `available=True`，选到 8.0，CPU 29 个传感器正常；
  但 gpu/motherboard 在 .NET 8 下报 `Could not load type MemoryMarshal` ——
  这是 LHM 0.9.6 的 net10.0 资产要求，**必须装 .NET 10 运行时**，
  已在 docs 里写明。


## [0.5.0] - 2026-12-11

### Added

- **CPU 风扇自动识别**（`utils/lhm/fan_pick.py`）。之前 CPU 卡片的风扇永远是空的：
  代码里写死 `first_value("motherboard", "Fan", "CPU Fan")`，而 ITE / Nuvoton 这类
  台式机 SuperIO 的风扇叫 `Fan #1` … `Fan #N`，名字永远对不上。
  现在不靠名字，靠判据：
  1. **配置覆盖** `fan_mapping`（`board` + `cpu`，主板不符则忽略）；
  2. **只有一路在转** → 直接采纳；
  3. **多路在转** → 比较转速变异系数（stdev/mean），CPU 风扇随温度调速、
     机箱风扇基本恒定；分差不够大就**不下结论**（CPU 卡不显示风扇，
     宁可不说也不说谎）。实测依据（i3-10100 满载 25s）：`Fan #2` CV=0.0132
     （CPU 散热器） vs `Fan #3` CV=0.0018（机箱），差 7 倍。
- **主板详情页新增「实时传感器」**：SuperIO 的风扇转速 + PWM + 温度，
  数据直接复用总览页采样线程已经算好的行，不额外刷新。

### Performance

- 零额外 LHM 开销：风扇与主板温度都从**同一张已刷新的快照**里取，
  不新增 `Accept`（那是刷新成本的全部来源，约 70ms），也不新增硬件组。
- 判定本身是纯 Python：`observe()+decide()` 实测 **12µs/帧**（1Hz 采样下
  占一帧的 0.0012%），判定器构造 0.8µs 且发生在后台采样线程里，
  启动路径上没增加任何东西。
- `_coefficient_of_variation` 手算而不用 `statistics.pstdev`：后者走精确
  有理数运算要 28µs，手算 1.5µs（18 倍），精度差异对 0.004 阈值无影响。
- 新增 `tools/bench_fan_pick.py` 可随时复测。

### Changed

- `LiveCpuWorker` 的 payload 增加 `fan_name` / `fan_confidence` / `fans` / `board_rows`；
  `fan` 改为“判定出的 CPU 风扇转速”（判不出就是 `None`）。
- `Settings.fan_mapping()` 与 `config.yml` 里的 `fan_mapping` 注释示例（默认不启用）。


## [0.4.1] - 2026-12-11

### Fixed

- **内存卡片不再一律甩锅给管理员权限**。上一版只要读到占用、没读到 DIMM 温度就显示
  「内存温度需管理员权限」，即使程序已经以管理员启动（本机实测即如此）。
  现在采样线程额外上报 `dimm_count`（SPD 里认识的内存条数量）：
  - `dimm_count > 0` 却没有任何温度 → 「**内存条无温度传感器**」——台式机 UDIMM、
    多数不带热敏电阻的 DDR4/DDR5 就是这种状态，是硬件本身没传感器；
  - `dimm_count == 0` → 仍然显示「内存温度需管理员权限」（SPD 走 SMBus，确实要提权）。

### Changed

- `utils/lhm/memory_info.py` 新增 `count_dimm_nodes()`，并把「Total / Virtual Memory」
  这类占用节点排除在内存条之外；DIMM 温度提取同样跳过占用节点。
## [0.4.0] - 2026-12-10

### Added

- **总览「内存」卡片改为实时监控**，与处理器卡片同一套样式：
  大数字 = 内存占用百分比（`psutil.virtual_memory()`，每秒，免费）、
  右上角 = **每根内存条的 DIMM 温度**（有几根显示几根，`30.5 °C · 29.2 °C`）、
  底部 = 60 点占用曲线。容量/通道信息仍在左侧「核心硬件」列表。
- `utils/lhm/memory_info.py`：`extract_dimm_temps()` / `extract_memory_load()`。
  **只有名字形如 `DIMM #0` 的才是真实读数**，`Thermal Sensor High Limit`、
  `Temperature Sensor Resolution` 之类阈值/分辨率必须过滤，否则会出现
  55 °C / 85 °C / 0.25 °C 这种假温度。
- 采样线程新增 `memory` 组：DIMM SPD 打开约 2.3 秒（一次性），
  之后每次 refresh 只多约 30ms；打开期间**先发一帧只有 psutil 的采样**，
  避免曲线一片空白。

### Changed

- `LiveCpuWorker` 的 payload 增加 `memory_load` / `memory_temps` / `sensors_ready`。

### Verified

- 管理员实机：占用 41%，`DIMM #0` 30.5 °C、`DIMM #2` 29.25 °C，8 次采样 7 次有温度。
- 282 测试通过（新增 `test_memory_card.py` 13 项）。

## [0.3.2] - 2026-12-10

### Changed

- **空间不够时改为折行，不再用省略号**。上一版用 ElidedLabel 把
  「46 °C · 1327 RPM · 38 W」截成「46 °C · 1327 RP…」，但实测卡片里
  是有地方的：182px 高 = 边距 20 + 间距 10 + 标题 24 + 数值 46 + 曲线 80，
  而曲线最小只需 46px——把标题行从 1 行撑到 2 行（+16px）后曲线仍有 52px。
  因此删掉 ElidedLabel，改为在标题行内按可用宽度折行，文字完整保留。
  - 曲线最小高度 56 → 38（缩放后 46），给两行标题让位
  - 宽卡（≥331px）仍是单行，曲线拿回 80px

## [0.3.1] - 2026-12-10

### Fixed

- **处理器卡片比其它卡宽、且窄窗压不下去**：根因是右上角那串
  「温度 41 °C · 风扇 1318 RPM · 30 W」用普通 `QLabel`，它的
  `minimumSizeHint` 等于整段文字宽度——栅格必须容纳这张卡的最小宽度，
  所以它被撑宽；窗口变窄时也降不下来。
  - 新增 `ElidedLabel`：最小宽度 0，超长时自绘省略号；**不改 widget 文本**，
    否则 sizeHint 会跟着省略结果一起变小（会越缩越小，最后只剩「…」）。
  - 四张卡统一 `setMinimumWidth`，栅格按 stretch 均分后宽度一致（实测差 0~1px）。
  - 右上角文案改紧凑：`46 °C · 1327 RPM · 38 W`，1440 宽度下可完整显示。

### Changed

- `ResponsiveGrid` 新增 `even_columns`：4 张卡只在 4 列 / 2 列之间切换，
  避免 3+1 那种落单排列；阈值调整为最小项宽 230。

## [0.3.0] - 2026-12-10

### Fixed

- **窄窗口下总览被挤压**：窗口变窄时四张指标卡被压到 208px，「11.0 GB」折成
  两行、存储卡被裁到边缘，右侧面板文字溢出。现在按可用宽度自动换行：
  - 指标卡：4 列 → 3 列（内容宽 <1300）→ 2 列（<900）
  - 左右面板：2 列 → 1 列上下堆叠（<约 800）
  - 实测窗宽 820/1000 → 指标 2 列 + 面板 1 列；1200 → 3 列；1440/1900 → 4 列

### Added

- `gui/components.py`：`ResponsiveGrid`（按宽度决定列数的栅格，列数不变时
  不重排，避免闪烁）。
- `tests/test_responsive_layout.py`（5 项）、`tools/probe_card_size.py`
  （量各宽度下的实际卡片尺寸）。
- 窄窗口截图 `prototypes/windows11/out/15-cpu-live-light-narrow.png`。

## [0.2.9] - 2026-12-10

### Changed

- **总览 CPU 卡片重新排版**：温度 / 风扇 / 功耗移到卡片右上角（与标题同排），
  腾出的纵向空间全部给占用曲线——曲线从固定 40px 变为弹性撑满，
  实测高度约 90px，起伏更容易看出趋势。
- `MetricCard` 新增 `meta_in_header`；`Sparkline` 新增 `fill_height`。

## [0.2.8] - 2026-12-10

### Changed

- **总览「处理器」卡片改为实时监控**：占用百分比（大数字）+ 温度 / 风扇 /
  功耗（副标题）+ 60 点占用曲线（底部面积图），替换原来静态的
  「24 核 · 24 线程 · 1.69 GHz」。核心/线程/频率仍可在左侧「核心硬件」列表看到。
- 占用用 `psutil` 每秒采样（1~5ms）；温度/风扇用 LHM 每 3 秒刷新一次
  （实测 refresh 稳定 375ms，1Hz 会吃掉近 40% 单核）。
- 采样线程只在总览页运行；`start_collect()` 前先停，避免与采集批次同时
  持有两个 LHM Computer。

### Added

- `gui/live_cpu.py`：`LiveCpuWorker`（QThread）+ 全局起停接口。
- `gui/components.py`：`Sparkline`（无坐标轴的极简面积图）、`MetricCard(chart=True)`。
- `tests/test_live_cpu.py`（11 项）、`tools/bench_live_refresh.py`、
  `tools/verify_live_cpu.py`、`prototypes/windows11/capture_live_cpu.py`。

### Verified

- 管理员实机：9 秒 7 个采样点，温度 46~47 °C、风扇 1363~1400 RPM、
  功耗 40~45 W 全部有值；无权限时副标题显示「温度/风扇需管理员权限」。
- 257 测试通过。

### Known

- 深色主题的该卡片未单独截图验证：离屏渲染切主题不稳定（浅/深结果互换）。
  卡片颜色全部取自 `theme.P`，实际切换主题会跟随。

## [0.2.7] - 2026-12-10

### Changed

- **GUI 版改为自动提权**：`build/hwinfo.spec` 设 `uac_admin=True`，manifest 变成
  `requireAdministrator`，双击即请求管理员权限，Python 侧无需改动。
  - 本机实测（`ConsentPromptBehaviorAdmin=0`）：静默提权、无弹窗，
    启动轨迹 `admin=True`，主窗口显示 735ms（提权前 726ms，无可感知开销）。
  - 默认 Windows 设置下仍会出现一次 UAC 确认框 —— 这是系统行为，无法绕过。
  - `HWInfoCLI.exe` 保持 `asInvoker`，脚本调用不被 UAC 打断。
- **传感器组拆分**：新增 `lhm.sensor_groups`（默认 `["gpu"]`）与
  `lhm.memory_spd`（默认 `false`）。`groups` 只用于静态信息，`sensor_groups`
  单独控制传感器开销。

### Measured

管理员模式逐组实测（`tools/bench_admin_lhm.py`）：

| 组 | open | refresh | 内容 |
|---|---|---|---|
| cpu | 458 ms | 406 ms | 51 个 CPU 温度/功耗/频率 |
| motherboard | 147 ms | 8 ms | 7 温度 + 8 风扇 + 14 电压 |
| **memory（DIMM SPD）** | **2332 ms** | 33 ms | 内存时序与温度 |
| gpu | 171 ms | 78 ms | 38 个传感器 |
| storage | 133 ms | 33 ms | 2 块盘 SMART |

结论：**瓶颈是 memory 组（2.3 秒），不是 storage**。因此 SPD 默认关闭，
传感器组默认只开 gpu。

### Added

- `tools/bench_admin_lhm.py`（提权下逐组基准）、`tools/inspect_manifest.py`
  （核对 EXE 的 manifest 与子系统）。

## [0.2.6] - 2026-12-10

### Changed

- **GPU 负载与显存改由 LHM 提供**：`负载_百分比`、`显存使用_MB` 取自 LHM 的
  `Load/GPU Core` 与 `SmallData/GPU Memory Used`；`显存_MB` 在原值不可用时由
  `GPU Memory Total` 补齐。pynvml 降级为兜底（只填空值，不覆盖 LHM 读数）。
- 采集类别含 `gpu`（或 `sensors`、或全量）时，LHM 会话以 `enable_sensors=True`
  打开，读取传感器。

### Added

- `utils/lhm/gpu_info.py`：GPU 名称归一化、PCI 标识提取、指标抽取与三级配对
  （名称 → PCI → 同厂商唯一候选；多候选一律放弃，避免串号）。
- `tests/test_lhm_gpu.py`（17 项）：配对、语义等价、兜底不覆盖、显存判定。
- `tools/probe_gpu_match.py`、`tools/verify_gpu_sources.py`：一次性诊断脚本。

### Notes

- **修正上一轮的判断**：LHM 的 Intel 核显节点没有 `GPU Core` 负载传感器，
  只有 `D3D 3D` 等引擎计数器，语义不同，因此核显的负载/显存使用仍为 `null`，
  不拿 D3D 计数器冒充整体负载。
- 本机全量采集 A/B（LHM 开 vs 关）：1.57s vs 1.58s，无可测差异（并行采集掩盖）。

## [0.2.5] - 2026-12-10

### Fixed

- **双击启动时黑框一闪**。根因是 pythonnet 初始化 coreclr 时，`clr_loader` 用
  `subprocess.check_output` 执行 `dotnet --list-runtimes` 探测 .NET 运行时，
  既无 `CREATE_NO_WINDOW` 也无隐藏 `startupinfo`，在无控制台的 GUI 进程里会分配
  真正的控制台窗口。现于 `import clr` 之前替换该函数，改走
  `utils.subprocess_safe`。
  - 实测：`pythonw` 下直接执行该命令产生 **2 个**可见控制台窗口；
    修复后启动轨迹中控制台窗口事件 **0 次**、未带 flags 的子进程 **0 次**。

### Added

- `utils/startup_trace.py` + `debug.cfg`：启动诊断（阶段时间戳、子进程审计、
  控制台窗口监控、未捕获异常），默认关闭，`HWINFO_STARTUP_TRACE=1` 或
  `debug.cfg` 里 `startup_trace=1` 启用，日志写 `%TEMP%\hwinfo_startup_<时间戳>.log`。
- `tests/test_lhm.py` 新增 3 项 clr_loader 补丁回归测试。

## [0.2.4] - 2026-12-10

### Added

- `utils/subprocess_safe.py`：子进程统一入口，强制 `CREATE_NO_WINDOW |
  CREATE_NEW_PROCESS_GROUP` 与隐藏 `startupinfo`，杜绝 GUI 版 EXE 启动
  子进程时弹出控制台窗口（黑框一闪）。
- `tests/test_subprocess_safe.py`（9 项），含**回归守卫**：扫描全项目，
  发现直接调用 `subprocess.run/Popen/call/check_output` 即失败。

### Changed

- `utils/powershell.py` 改为复用 `subprocess_safe`，不再自行拼接
  `creationflags`，避免两套实现漂移。

### Notes

- 对照实测（pythonw 模拟无控制台父进程调用 netsh）：不带 flags 出现
  5~6 次可见 `PseudoConsoleWindow`；经封装后 0 次。

## [0.2.3] - 2026-12-10

### Added

- LHM 惰性刷新：`LhmSession(enable_sensors=False)` 为默认，不开启硬件组、
  不遍历硬件树，只读 `Open()` 阶段已填充的 SMBIOS。本机 `Open()` 从
  391~592ms 降到 10~11ms。
- 打包自检入口：`HWINFO_VERIFY_LHM=1` 时进程只跑 LHM 加载验证后退出，
  结果写入 `%TEMP%\hwinfo_lhm_verify.json`（`HWINFO_VERIFY_OUT` 可覆盖）。
  用于验证 `console=False` 的单文件 EXE 里 pythonnet + coreclr 是否可用。
- `build/hwinfo-cli.spec`：控制台变体 `dist/HWInfoCLI.exe`，便于在终端
  直接跑 `--debug` / `--json` 排查问题。
- CLI `--debug` 新增 LHM 诊断行（运行时/DLL 目录/会话状态/权限/耗时）。

### Verified

- **单文件 EXE 打包验证通过**：`frozen=true` 环境下 DLL 加载、`Computer.Open`、
  SMBIOS 读取（主板/BIOS/CPU/2 条内存）、传感器遍历（162 个传感器）全部成功。
- EXE 体积 52.42 MB（0.2.0 为 48.20 MB）。

## [0.2.2] - 2026-12-10

### Changed

- **CPU 采集改为先 LHM 后 WMI**：名称、插槽、核心数、线程数四项由
  LibreHardwareMonitorLib 的 SMBIOS 提供，读不到时自动回退 WMI。
  其余字段（厂商、架构、基础频率、缓存、指令集、虚拟化、负载）保持原实现，
  原因见 `docs/lhm-integration.md` 的字段判定表。
- 采集批次共用一个 LHM 会话（`utils/lhm/provider.py`）：`Open()` 昂贵，
  不允许各 collector 各自打开。

### Fixed

- pythonnet 每次新建 `IVisitor` 实现类会抛
  `Duplicate type name within an assembly`，导致之后所有 `Computer` 构造失败。
  Visitor 改为全局只注册一次。

### Added

- `utils/lhm/provider.py`、`tests/test_lhm_provider.py`（11 项）。

## [0.2.1] - 2026-12-10

### Added

- LibreHardwareMonitorLib 接入层 `utils/lhm/`：托管 DLL 加载、`LhmSession` 生命周期、
  归一化快照 `LhmSnapshot`、传感器类型与单位换算。**尚未接入任何 collector 或页面**，
  现有采集行为不变。
- `config/default.yaml` 新增 `lhm` 段：`enabled`、`fallback_to_wmi`、`groups`、`open_timeout`。
- 打包配置纳入 `utils/lhm/runtimes` 与 `clr` 隐式导入。
- 依赖 `pythonnet>=3.0.3`。
- 文档 `docs/lhm-integration.md`、`utils/lhm/runtimes/README.md`。
- 测试 `tests/test_lhm.py`（25 项，含真实会话的跳过保护）。

### Notes

- LHM 需要 .NET 10 运行时与 coreclr，DLL 必须平铺；单文件 EXE 加载尚未验证。
- 非管理员下读取不到存储节点与 CPU 温度，见 `docs/lhm-integration.md`。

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
- 总览页移除“本机 · 主机名”标题，保留主板/系统摘要与采集状态。
- 左侧导航栏宽度由约 240px 缩小到 184px，扩大硬件信息展示区域。

### Verification

- `python -m pytest -q`：**177 passed**（新增标签切换不产生顶层窗口、指标卡等高、芯片组摘要与采集归一化、内存通道名称回归测试）。
- `python -m compileall -q gui config core collectors formatters cli utils main.py`：通过。
- PyInstaller 6.12.0 单文件构建成功：`dist/HWInfo.exe`。
- EXE 启动冒烟：主窗口标题 `HWInfo - Windows 硬件检测工具`，进程响应正常，可正常关闭。
- 最终 EXE：50,540,933 字节，SHA256 `705AA145A844F1C1C826889998EDC8D8F1991A9F401F62A8B2148F8B940B752C`。
- 弹窗回归：EXE 刷新前后可见顶层窗口数量始终为 1。
