"""
collectors/gpu.py - 显卡信息采集
"""
import re
import winreg

from core.base import BaseCollector, CollectorError
from core.registry import register_collector
from utils.logger import get_logger
from utils.wmi_helper import get_wmi, parse_wmi_date_only
from utils.format_utils import bytes_to_mb

logger = get_logger(__name__)

# pynvml 可用性缓存（避免无 N 卡机器每次采集都重复 import/init）
_NVML: object | None = None       # pynvml 模块引用（None=不可用）
_NVML_CHECKED = False             # 是否已检测过可用性


def _get_nvml():
    """获取 pynvml 模块（首次调用检测，结果缓存）"""
    global _NVML, _NVML_CHECKED
    if _NVML_CHECKED:
        return _NVML
    _NVML_CHECKED = True
    try:
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", FutureWarning)
            import pynvml
        pynvml.nvmlInit()
        _NVML = pynvml
    except Exception:
        _NVML = None
    return _NVML


# ---------------------------------------------------------------- 显卡分类

def _normalize_gpu_name(text: str | None) -> str:
    """归一化显卡名：去掉商标标记、统一小写、压缩空白。

    ``Intel(R) Arc(TM) A770 Graphics`` → ``intel arc a770 graphics``。
    WMI 给的名字普遍带 ``(R)`` / ``(TM)``，不归一化会让关键词匹配全部失效
    （0.9.3 跨机器审查发现）。
    """
    if not text:
        return ""
    lowered = str(text).lower()
    for mark in ("(r)", "(tm)", "®", "™"):
        lowered = lowered.replace(mark, "")
    return re.sub(r"\s+", " ", lowered).strip()


#: 核显关键词（都不含型号数字，避免把独显吞掉）
_IGPU_KEYWORDS = (
    "uhd graphics", "iris", "hd graphics", "arc graphics",
    "radeon graphics", "vega",
)
#: 独显关键词
_DGPU_KEYWORDS = (
    "geforce", "quadro", "tesla", "rtx", "gtx", "firepro",
    "radeon rx", "radeon pro", "radeon hd",
)
#: 独显型号：Arc A/B + 三位数字、Radeon RX/R7/R9/Pro/HD
_DGPU_MODEL_RE = re.compile(r"(?:arc\s*[ab]\d{3}|radeon\s*(?:rx|r\d|pro|hd)\b)")


@register_collector
class GPUCollector(BaseCollector):
    name = "gpu"
    label = "显卡"
    order = 50

    def collect(self) -> dict:
        """采集显卡信息"""
        try:
            c = get_wmi()
            controllers = c.Win32_VideoController()
        except Exception as e:
            raise CollectorError(self.name, f"无法访问显卡信息: {e}")

        if not controllers:
            raise CollectorError(self.name, "未检测到显卡")

        gpu_list = []
        for gpu in controllers:
            gpu_info = self._parse_gpu(gpu)
            gpu_list.append(gpu_info)

        # 先用 LHM 补实时数据（负载/显存），不可用时由 pynvml 兜底
        try:
            self._enrich_from_lhm(gpu_list)
        finally:
            # 内部配对用的设备 ID 不能泄漏到输出里
            for item in gpu_list:
                item.pop("_pnp_device_id", None)

        # pynvml 兜底：只填 LHM 没给出的值
        self._enrich_nvidia_data(gpu_list)

        return {"显卡列表": gpu_list}

    def get_brief_fields(self) -> list[str]:
        return ["显卡列表"]

    def _parse_gpu(self, gpu) -> dict:
        """解析单个显卡信息"""
        name = gpu.Name or ""
        adapter_compat = gpu.AdapterCompatibility or ""

        # WMI 名称/厂商缺失时，用离线 pci.ids 数据库兜底翻译
        name, adapter_compat = self._fallback_pci_info(
            name, adapter_compat, gpu.PNPDeviceID
        )
        if not name:
            name = "未知显卡"

        # 判断独显/核显
        gpu_type = self._classify_gpu(name, adapter_compat, gpu.PNPDeviceID)

        # 显存：优先读注册表 qwMemorySize（QWORD，>4GB 不溢出）；
        # WMI AdapterRAM 是 uint32，>4GB 会饱和成 0xFFF00000 附近的值。
        vram_mb = self._resolve_vram_mb(
            gpu.AdapterRAM, self._read_vram_from_registry(gpu.PNPDeviceID)
        )

        # 分辨率
        resolution = None
        if gpu.CurrentHorizontalResolution and gpu.CurrentVerticalResolution:
            resolution = f"{gpu.CurrentHorizontalResolution}×{gpu.CurrentVerticalResolution}"

        # 状态
        status = gpu.Status or "未知"
        if status == "OK":
            status = "正常"
        elif gpu.ConfigManagerErrorCode and gpu.ConfigManagerErrorCode != 0:
            status = "已禁用"

        return {
            "类型": gpu_type,
            "名称": name,
            "厂商": adapter_compat or None,
            "显存_MB": vram_mb,
            "驱动版本": gpu.DriverVersion or None,
            "驱动日期": parse_wmi_date_only(gpu.DriverDate),
            "当前分辨率": resolution,
            "刷新率_Hz": gpu.CurrentRefreshRate or None,
            "状态": status,
            "负载_百分比": None,   # 由 LHM 补充，缺失时 pynvml 兜底
            "显存使用_MB": None,   # 同上
            # 仅供 LHM 配对使用，collect() 结束前会被移除
            "_pnp_device_id": gpu.PNPDeviceID or "",
        }

    @staticmethod
    def _resolve_vram_mb(adapter_ram, registry_mb: int | None) -> int | None:
        """合并注册表与 WMI 的显存值（单位 MB）。

        注册表 HardwareInformation.qwMemorySize 是 64 位值，优先使用；
        WMI AdapterRAM 在 >= 0xFFF00000（约 4095MB）时视为 uint32 溢出/饱和，
        不再当成真实显存（否则 8GB AMD 卡会显示 4095MB）。
        """
        if registry_mb is not None:
            return registry_mb

        try:
            raw = int(adapter_ram or 0)
        except (TypeError, ValueError):
            return None

        if 0 < raw < 0xFFF00000:
            return bytes_to_mb(raw)
        return None

    @staticmethod
    def _read_vram_from_registry(pnp_id: str | None) -> int | None:
        """从显示适配器类注册表读取真实显存（MB）。

        路径：
        HKLM\\SYSTEM\\CurrentControlSet\\Control\\Class\\
            {4d36e968-e325-11ce-bfc1-08002be10318}\\<NNNN>\\
            HardwareInformation.qwMemorySize

        用 VEN/DEV 匹配设备，未找到时返回 None。
        """
        if not pnp_id or not isinstance(pnp_id, str):
            return None

        match = re.search(r"VEN_([0-9A-F]{4})&DEV_([0-9A-F]{4})", pnp_id.upper())
        if not match:
            return None
        ven_dev = f"VEN_{match.group(1)}&DEV_{match.group(2)}"

        class_path = (
            r"SYSTEM\CurrentControlSet\Control\Class"
            r"\{4d36e968-e325-11ce-bfc1-08002be10318}"
        )

        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, class_path) as root:
                subkey_count = winreg.QueryInfoKey(root)[0]
                for i in range(subkey_count):
                    try:
                        subkey = winreg.EnumKey(root, i)
                    except OSError:
                        break

                    try:
                        with winreg.OpenKey(root, subkey) as key:
                            try:
                                matching, _ = winreg.QueryValueEx(
                                    key, "MatchingDeviceId"
                                )
                            except FileNotFoundError:
                                continue
                            if not isinstance(matching, str):
                                continue
                            if ven_dev not in matching.upper():
                                continue

                            try:
                                size, _ = winreg.QueryValueEx(
                                    key, "HardwareInformation.qwMemorySize"
                                )
                            except FileNotFoundError:
                                continue
                            if isinstance(size, int) and size > 0:
                                return bytes_to_mb(size)
                    except OSError:
                        continue
        except OSError:
            logger.debug("读取显卡注册表显存失败", exc_info=True)
            return None

        return None

    def _fallback_pci_info(
        self, name: str, vendor: str, pnp_id: str | None
    ) -> tuple[str, str]:
        """WMI 名称/厂商缺失时，用内置 pci.ids 离线库兜底翻译。

        降级链（需求文档）：WMI 名称 → pci.ids 设备名 → 原始名称。
        数据库按需加载（首次调用才解析 data/pci.ids），
        名称/厂商齐全的主流机器不会触发加载开销。
        """
        if not pnp_id or "PCI\\" not in pnp_id.upper():
            return name, vendor

        generic_names = ("", "未知显卡")
        needs_name = name in generic_names or "video controller" in name.lower()
        needs_vendor = not vendor
        if not (needs_name or needs_vendor):
            return name, vendor

        try:
            from utils.pci_ids import get_pci_db
            db = get_pci_db()
            if not db.is_loaded:
                return name or "未知显卡", vendor

            if needs_name:
                resolved = db.resolve_name(pnp_id)
                if resolved:
                    # 完整设备名（含厂商前缀），厂商字段无需重复填充
                    return resolved, vendor
            elif needs_vendor:
                m = re.search(r"VEN_([0-9A-F]{4})", pnp_id.upper())
                if m:
                    vendor_name = db.get_vendor(m.group(1))
                    if vendor_name:
                        return name, vendor_name
        except Exception:
            pass
        return name or "未知显卡", vendor

    def _classify_gpu(self, name: str, adapter_compat: str, pnp_id: str | None) -> str:
        """判断是独显还是核显（先归一化名字，再按关键词判）。

        **归一化是必须的**：WMI 给的名字普遍带商标标记（``Intel(R) Arc(TM) A770
        Graphics`` / ``AMD Radeon(TM) RX 7900 XTX``），旧实现直接拿原串做子串匹配，
        于是 Arc A750/A770 因 ``(TM)`` 匹配不上 ``"arc a7"`` → 「未知」，
        而不带标记的 ``Intel Arc A380`` 又会命中 ``"arc a3"`` → 独显被误判成核显。

        判定顺序：核显关键词 → 独显关键词 → 独显型号正则 → NVIDIA 厂商 → 未知。
        """
        name_lower = _normalize_gpu_name(name)
        compat_lower = _normalize_gpu_name(adapter_compat)
        pnp_lower = (pnp_id or "").lower()

        # 1) 明确的核显名（都不带型号数字）
        for kw in _IGPU_KEYWORDS:
            if kw in name_lower:
                return "核显"

        # 2) 明确的独显名
        for kw in _DGPU_KEYWORDS:
            if kw in name_lower:
                return "独显"
        if _DGPU_MODEL_RE.search(name_lower):
            return "独显"

        # 3) 厂商兜底：NVIDIA 只有独显
        if "nvidia" in compat_lower or "ven_10de" in pnp_lower:
            return "独显"

        # 4) 认不出来就说未知，不猜
        return "未知"

    def _enrich_from_lhm(self, gpu_list: list[dict]) -> bool:
        """用 LHM 的快照补充负载与显存，返回是否成功补充了任何数据。

        只填「空着的」字段，不覆盖已有值——LHM 不可用或某项传感器缺失时
        保持 None，交给 pynvml 兜底。
        """
        try:
            from utils.lhm import provider
            from utils.lhm import gpu_info

            if not provider.is_active():
                return False
            stats = gpu_info.extract_stats(provider.snapshot())
            if not stats:
                return False
        except Exception:
            logger.debug("读取 LHM 显卡数据失败", exc_info=True)
            return False

        filled = False
        for gpu in gpu_list:
            entry = gpu_info.match(
                stats,
                gpu.get("名称") or "",
                gpu.get("_pnp_device_id") or "",
                _vendor_hint(gpu),
            )
            if not entry:
                continue
            if gpu.get("负载_百分比") is None and entry["load_pct"] is not None:
                gpu["负载_百分比"] = entry["load_pct"]
                filled = True
            if gpu.get("显存使用_MB") is None and entry["vram_used_mb"] is not None:
                gpu["显存使用_MB"] = entry["vram_used_mb"]
                filled = True
            if entry["vram_total_mb"] and _vram_looks_wrong(gpu.get("显存_MB")):
                gpu["显存_MB"] = entry["vram_total_mb"]
                filled = True
        return filled

    def _enrich_nvidia_data(self, gpu_list: list[dict]) -> None:
        """用 pynvml 补充 NVIDIA 显卡的实时数据。

        作为 LHM 的**兜底**：只填仍为空的值，不覆盖 LHM 已经给出的读数。
        """
        nvml = _get_nvml()
        if nvml is None:
            return

        try:
            device_count = nvml.nvmlDeviceGetCount()

            nvidia_gpus = [g for g in gpu_list if "nvidia" in (g.get("厂商") or "").lower()]

            for i in range(min(device_count, len(nvidia_gpus))):
                handle = nvml.nvmlDeviceGetHandleByIndex(i)

                # GPU 利用率
                if nvidia_gpus[i].get("负载_百分比") is None:
                    try:
                        util = nvml.nvmlDeviceGetUtilizationRates(handle)
                        nvidia_gpus[i]["负载_百分比"] = util.gpu
                    except Exception:
                        pass

                # 显存使用
                try:
                    mem_info = nvml.nvmlDeviceGetMemoryInfo(handle)
                    if nvidia_gpus[i].get("显存使用_MB") is None:
                        nvidia_gpus[i]["显存使用_MB"] = round(mem_info.used / (1024 ** 2))
                    # WMI AdapterRAM 是 uint32，>4GB 会溢出成错误值；
                    # 总量仍异常时用 pynvml 修正
                    if _vram_looks_wrong(nvidia_gpus[i].get("显存_MB")):
                        nvidia_gpus[i]["显存_MB"] = round(mem_info.total / (1024 ** 2))
                except Exception:
                    pass
        except Exception:
            pass  # 初始化失败（无 N 卡等），跳过


def _vendor_hint(gpu: dict) -> str | None:
    """根据显卡条目推断 LHM 厂商类别，用于收窄配对候选。"""
    name = (gpu.get("名称") or "").lower()
    compat = (gpu.get("厂商") or "").lower()
    text = f"{name} {compat}"
    if "nvidia" in text:
        return "nvidia"
    if "amd" in text or "radeon" in text or "ati" in text:
        return "amd"
    if "intel" in text:
        return "intel"
    return None


def _vram_looks_wrong(vram_mb) -> bool:
    """判断显存总量是否缺失或不可用，需要被覆盖。

    注意**不要**按数值大小判断：11264 MB（11 GB 卡）是完全正常的值。
    WMI ``AdapterRAM`` 的 uint32 饱和/溢出问题已由
    :meth:`GPUCollector._resolve_vram_mb` 处理，走到这里时该字段要么已经
    可信，要么是 None。所以这里只判空与非正值。
    """
    if vram_mb is None:
        return True
    try:
        return int(vram_mb) <= 0
    except (TypeError, ValueError):
        return True

