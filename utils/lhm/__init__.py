"""
utils/lhm - LibreHardwareMonitorLib 接入层

把 LHM 的硬件树与传感器读数归一化成项目既有的 JSON 友好结构，
供 collectors 与 GUI 使用。任何一步失败都不抛到调用方：上层拿到
``LhmSnapshot.available == False`` 与原因，自行回退到 WMI。

依赖：pythonnet（coreclr）+ LHM 0.9.6 及其托管依赖 DLL，见 utils/lhm/runtimes/README.md。
"""
