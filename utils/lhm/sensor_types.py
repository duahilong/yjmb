"""
utils/lhm/sensor_types.py - 传感器类型与单位映射

LHM 的 ``SensorType`` 枚举是唯一能稳定判定的语义来源。单位只用于展示，
**不要**按类型硬算数值：同一 SensorType 下 LHM 的数值尺度并不统一，例如
``Data`` 在内存节点上是 GB 数值、在 NVIDIA 显存上是 MB 数值。需要换算时
必须按 ``(HardwareType, 传感器名)`` 逐项处理，见 units.py。
"""

# SensorType 枚举名 → 中文显示名
SENSOR_LABELS = {
    "Voltage": "电压",
    "Current": "电流",
    "Power": "功耗",
    "Clock": "频率",
    "Temperature": "温度",
    "Load": "负载",
    "Frequency": "频率",
    "Fan": "风扇转速",
    "Flow": "流速",
    "Control": "控制值",
    "Level": "占比",
    "Factor": "计数",
    "Data": "数据量",
    "SmallData": "数据量",
    "Throughput": "吞吐",
    "TimeSpan": "时长",
    "Energy": "能量",
    "Noise": "噪声",
    "Conductivity": "电导率",
    "Humidity": "湿度",
    "Timing": "时序",
}

# SensorType → 展示单位（仅作默认值，实际以 units.unit_for 为准）
SENSOR_UNITS = {
    "Voltage": "V",
    "Current": "A",
    "Power": "W",
    "Clock": "MHz",
    "Temperature": "°C",
    "Load": "%",
    "Frequency": "Hz",
    "Fan": "RPM",
    "Flow": "L/h",
    "Control": "%",
    "Level": "%",
    "Factor": "",
    "Data": "B",
    "SmallData": "B",
    "Throughput": "B/s",
    "TimeSpan": "s",
    "Energy": "mWh",
    "Noise": "dBA",
    "Conductivity": "µS/cm",
    "Humidity": "%",
    "Timing": "ns",
}

# HardwareType 枚举名 → 对应的项目类别（None 表示不接入本项目）
HARDWARE_CATEGORY = {
    "Cpu": "cpu",
    "Motherboard": "motherboard",
    "SuperIO": "motherboard",
    "EmbeddedController": "motherboard",
    "Memory": "memory",
    "GpuNvidia": "gpu",
    "GpuAmd": "gpu",
    "GpuIntel": "gpu",
    "Storage": "storage",
    "Network": "network",
    "Battery": None,
    "Cooler": None,
    "Psu": None,
    "PowerMonitor": None,
}

# HardwareType → 采集时需要开启的 Computer 属性名
GROUP_FLAGS = {
    "cpu": "IsCpuEnabled",
    "motherboard": "IsMotherboardEnabled",
    "memory": "IsMemoryEnabled",
    "gpu": "IsGpuEnabled",
    "storage": "IsStorageEnabled",
    "network": "IsNetworkEnabled",
}


def sensor_label(sensor_type: str) -> str:
    """传感器类型的中文名"""
    return SENSOR_LABELS.get(sensor_type, sensor_type)


def default_unit(sensor_type: str) -> str:
    """传感器类型的默认单位（可能为空字符串）"""
    return SENSOR_UNITS.get(sensor_type, "")


def category_for_hardware(hardware_type: str) -> str | None:
    """HardwareType 归属的项目类别，未接入返回 None"""
    return HARDWARE_CATEGORY.get(hardware_type)
