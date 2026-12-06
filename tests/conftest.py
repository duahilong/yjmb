"""
tests/conftest.py - 共享 fixtures
"""
import pytest


@pytest.fixture
def sample_cpu_data():
    """CPU 模块的模拟采集结果"""
    return {
        "名称": "Intel(R) Core(TM) i7-13700K",
        "厂商": "GenuineIntel",
        "架构": "x64",
        "插槽": "LGA1700",
        "核心数": 16,
        "线程数": 24,
        "基础频率_MHz": 3400,
        "L2缓存_MB": 24,
        "L3缓存_MB": 30,
        "指令集": ["SSE", "SSE2", "AVX", "AVX2"],
        "虚拟化": True,
        "当前负载_百分比": 12.5,
    }


@pytest.fixture
def sample_storage_data():
    """存储模块的模拟采集结果"""
    return {
        "磁盘列表": [
            {
                "型号": "Samsung SSD 980 PRO 1TB",
                "类型": "SSD",
                "接口": "NVMe",
                "容量_GB": 931.5,
                "固件": "5B2QGXA7",
                "序列号": "S5GXNY0R123456",
                "分区": [
                    {"盘符": "C:", "标签": "系统", "文件系统": "NTFS",
                     "已用_GB": 200.5, "总计_GB": 930.6},
                ],
            },
            {
                "型号": "WDC WD20EZAZ-00GGJB0",
                "类型": "HDD",
                "接口": "SATA",
                "容量_GB": 1863.0,
                "固件": "80.00A80",
                "序列号": "WD-WCC123456789",
                "分区": [
                    {"盘符": "D:", "标签": "数据", "文件系统": "NTFS",
                     "已用_GB": 800.0, "总计_GB": 1862.9},
                ],
            },
        ]
    }


@pytest.fixture
def sample_collect_result(sample_cpu_data, sample_storage_data):
    """模拟的 CollectResult"""
    from core.manager import CollectResult
    return CollectResult(
        data={"cpu": sample_cpu_data, "storage": sample_storage_data},
        errors=[],
        warnings=[],
        elapsed_seconds=1.23,
    )


@pytest.fixture
def sample_full_data(sample_cpu_data, sample_storage_data):
    """包含多设备的完整采集结果，用于 GUI 总览/详情测试。"""
    return {
        "os": {
            "系统名称": "Microsoft Windows 11 专业工作站版",
            "版本号": "10.0.26300",
            "系统架构": "64 位",
            "安装日期": "2025-03-12",
            "上次启动": "2026-12-06 08:10:00",
            "系统目录": r"C:\WINDOWS",
            "用户名": "tester",
        },
        "motherboard": {
            "厂商": "Micro-Star International Co., Ltd.",
            "型号": "Z790MPOWER",
            "版本": "MS-7E01",
            "芯片组": "Z790",
            "BIOS_厂商": "American Megatrends",
            "BIOS_版本": "P.60",
            "BIOS_日期": "2026-09-24",
            "UEFI": True,
            "TPM": "已检测到 (v2.0)",
        },
        "cpu": sample_cpu_data,
        "memory": {
            "总容量_GB": 48.0,
            "已使用_GB": 22.4,
            "使用率_百分比": 46.7,
            "插槽总数": 4,
            "已用插槽": 2,
            "通道模式": "双通道",
            "内存条": [
                {"插槽": "DIMM_A1", "厂商": "Golden Empire", "型号": "DDR5-7200",
                 "容量_GB": 24.0, "类型": "DDR5", "频率_MHz": 7200, "CL": 36,
                 "电压_V": 1.35, "序列号": "GE0001"},
                {"插槽": "DIMM_B1", "厂商": "Golden Empire", "型号": "DDR5-7200",
                 "容量_GB": 24.0, "类型": "DDR5", "频率_MHz": 7200, "CL": 36,
                 "电压_V": 1.35, "序列号": "GE0002"},
            ],
        },
        "gpu": {
            "显卡列表": [
                {"类型": "独显", "名称": "NVIDIA GeForce RTX 2080 Ti", "厂商": "NVIDIA",
                 "显存_MB": 11264, "驱动版本": "32.0.16.1088", "状态": "正常",
                 "分辨率": "3840×2160", "刷新率_Hz": 120, "负载_百分比": 0},
                {"类型": "核显", "名称": "Intel UHD Graphics", "厂商": "Intel",
                 "显存_MB": 2048, "驱动版本": "32.0.101.7092", "状态": "正常"},
            ],
        },
        "storage": sample_storage_data,
        "network": {
            "网卡列表": [
                {"名称": "Intel Wi-Fi 6E AX211", "类型": "无线", "厂商": "Intel",
                 "状态": "已连接", "速率_Gbps": 2.4, "IPv4": "192.168.1.100",
                 "SSID": "HomeWiFi", "信号_dBm": -52, "驱动版本": "23.140.0.3"},
                {"名称": "Realtek 2.5GbE", "类型": "以太网", "厂商": "Realtek",
                 "状态": "已连接", "速率_Gbps": 2.5, "IPv4": "192.168.1.101",
                 "驱动版本": "10.75.324.2025"},
            ],
        },
        "audio": {
            "音频设备列表": [
                {"名称": "Realtek High Definition Audio", "位置": "板载",
                 "厂商": "Realtek", "驱动版本": "6.0.8988.1", "状态": "正常"},
            ],
        },
        "monitor": {
            "显示器列表": [
                {"型号": "G322U", "厂商": "GTR", "分辨率": "3840×2160",
                 "刷新率_Hz": 120, "状态": "活动", "制造年份": 2023, "制造周": 13},
                {"型号": "PHL 275M1RZ", "厂商": "PHL", "分辨率": "1920×1080",
                 "刷新率_Hz": 60, "状态": "未连接", "制造年份": 2021, "制造周": 2},
            ],
        },
    }


@pytest.fixture
def mini_pci_ids_file(tmp_path):
    """创建一个迷你 pci.ids 测试文件"""
    content = """\
# 测试用 pci.ids
10de  NVIDIA Corporation
\t1234  Test GPU Device
\t5678  Another GPU
8086  Intel Corporation
\t0046  Core Processor Integrated Graphics
"""
    filepath = tmp_path / "test_pci.ids"
    filepath.write_text(content, encoding="utf-8")
    return str(filepath)
