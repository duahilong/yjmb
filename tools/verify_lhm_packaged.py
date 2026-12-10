"""
tools/verify_lhm_packaged.py - 命令行包装

真正的自检逻辑在 ``utils/verify_lhm.py``（打包后可导入）。
本脚本只是源码环境下的便捷入口：

    python tools/verify_lhm_packaged.py
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from utils.verify_lhm import run_verify  # noqa: E402

if __name__ == "__main__":
    sys.exit(run_verify())
