"""验证 LHM 与 pynvml 两条来源的独立性（一次性诊断脚本）。"""
import sys

sys.path.insert(0, r"D:\Code-Project\jkmb")

import collectors.gpu as gpu_mod
import config.settings as settings_mod
from collectors.gpu import GPUCollector
from core.manager import _lhm_batch


def collect_with(lhm: bool, nvml: bool):
    orig_lhm = settings_mod.Settings.is_lhm_enabled
    orig_nvml = gpu_mod._get_nvml
    settings_mod.Settings.is_lhm_enabled = lambda self: lhm
    if not nvml:
        gpu_mod._get_nvml = lambda: None
    try:
        with _lhm_batch(["gpu"]):
            return GPUCollector().collect()["显卡列表"]
    finally:
        settings_mod.Settings.is_lhm_enabled = orig_lhm
        gpu_mod._get_nvml = orig_nvml


def show(tag, rows):
    for item in rows:
        print("{tag} | {name:<28} 显存={vram} 已用={used} 负载={load}".format(
            tag=tag,
            name=item["名称"][:28],
            vram=item["显存_MB"],
            used=item["显存使用_MB"],
            load=item["负载_百分比"],
        ))


a = collect_with(lhm=True, nvml=True)
b = collect_with(lhm=True, nvml=False)
c = collect_with(lhm=False, nvml=True)

show("A LHM+NVML", a)
show("B 仅 LHM  ", b)
show("C 仅 NVML ", c)

leaked = [k for k in a[0] if str(k).startswith("_")]
print()
print("输出里是否残留内部字段:", leaked or "无")
print("B 是否拿到 NVIDIA 负载:", b[0]["负载_百分比"] is not None)
print("C 是否拿到 Intel 负载:", c[1]["负载_百分比"] is not None)
