"""一次性对比探测：LHM GPU 节点 vs WMI 显卡条目。"""
import sys
sys.path.insert(0, r"D:\Code-Project\jkmb")

from utils.lhm import provider
from utils.lhm.units import normalize
from utils.wmi_helper import get_wmi

WANT = {
    "GPU Core", "GPU Memory", "GPU Memory Total", "GPU Memory Used", "GPU Memory Free",
    "D3D Shared Memory Total", "D3D Shared Memory Used", "GPU Core Voltage",
    "GPU Power", "GPU Package", "GPU Board Power",
}

provider.reset()
with provider.open_batch(("cpu", "motherboard", "memory", "gpu", "storage"), enable_sensors=True):
    snap = provider.snapshot()
    print("=== LHM GPU 节点 ===")
    for node in snap.nodes("gpu"):
        print(f"  type={node['type']:10} name={node['name']!r}")
        print(f"      identifier={node['identifier'][:60]}")
        for sensor in node["sensors"]:
            if sensor["name"] in WANT:
                unit, value = normalize("gpu", sensor["type"], sensor["name"], sensor["value"], sensor["unit"])
                print(f"      {sensor['type']:10} {sensor['name']:24} raw={sensor['value']} -> {value} {unit}")
provider.reset()

print()
print("=== WMI 显卡 ===")
wmi = get_wmi()
for v in wmi.Win32_VideoController():
    if v.Name:
        print(f"  name={v.Name!r}")
        print(f"      AdapterRAM={v.AdapterRAM} Status={v.Status} Driver={v.DriverVersion}")
        print(f"      PNPDeviceID={(v.PNPDeviceID or '')[:70]}")
