"""
utils/wmi_helper.py - WMI 连接管理与通用工具

注意：WMI 基于 COM，每个线程必须独立初始化 COM 并创建自己的连接。
不能使用全局共享连接跨线程。
"""
import os
import threading

from utils.logger import get_logger

logger = get_logger(__name__)

# 使用线程本地存储，每个线程拥有独立的 WMI 连接
_thread_local = threading.local()

# win32com 动态分发（Dispatch/GetObject）存在全局类型缓存，
# 多线程并发首次初始化会触发竞态（"接口未知"/"参数错误"等间歇性 COM 错误），
# 因此连接的首次创建需全局串行化。
_init_lock = threading.Lock()

_DEFAULT_NAMESPACE = "root\\cimv2"

# pywin32 的 gencache 在 `import win32com.client` 时会用 pickle 读
# `%TEMP%\gen_py\<版本>\dicts.dat`。这个缓存文件损坏（首字节变成 0x00，写入中断 / 掉电 /
# 清理工具清零都可能）时 import 直接抛 `_pickle.UnpicklingError: invalid load key, '\x00'.`，
# 而 gencache 的 `__init__()` 只 catch `OSError`（走 `Rebuild()`），捕不到它 ——
# 结果是 **所有** 走 WMI 的采集器同时失败，报错还是用户无法自行诊断的 pickle 术语。
# 下面在「失败点确实落在 gencache 里」时删掉那个可再生缓存并重试一次。
_gencache_heal_attempted = False


def _is_gencache_failure(exc: BaseException) -> bool:
    """异常是否发生在 pywin32 的 ``win32com/client/gencache.py`` 里。

    看 traceback **最后一帧**的源码文件名，而不是匹配错误文本：只有真的卡在 gencache
    读缓存时才动手，其它 import 失败（缺依赖、DLL 加载失败……）原样抛出，不会误删文件。
    """
    tb = exc.__traceback__
    last = None
    while tb is not None:
        last = tb
        tb = tb.tb_next
    if last is None:
        return False
    filename = last.tb_frame.f_code.co_filename.replace("\\", "/")
    return filename.endswith("win32com/client/gencache.py")


def _drop_gencache_dicts() -> str:
    """删掉 ``win32com.__gen_path__\\dicts.dat``（可再生缓存），返回它的路径。

    只删这一个文件、不删目录：`gen_py` 里其它是普通 ``.py`` 模块，gencache 的
    ``Rebuild()`` 正是靠扫目录重建索引并 ``_SaveDicts()`` 写回。
    """
    try:
        import win32com

        path = os.path.join(win32com.__gen_path__, "dicts.dat")
    except Exception:
        return os.path.join("gen_py", "dicts.dat")

    try:
        os.remove(path)
        logger.warning("pywin32 类型库缓存损坏，已删除并交给 pywin32 重建: %s", path)
    except OSError as exc:
        logger.warning("pywin32 类型库缓存删除失败（%s）: %s", path, exc)
    return path


def _do_import_wmi():
    """真正执行 ``import wmi``（单独成函数，便于测试替换）。"""
    import wmi

    return wmi


def import_wmi():
    """``import wmi``，附带一次 pywin32 类型库缓存损坏的自愈。

    正常路径只多一次函数调用（无额外 import、无额外 IO）；只有 import 失败且失败点
    落在 gencache 里时才删缓存重试一次，且整个进程只试一次（避免删-重建循环）。
    """
    global _gencache_heal_attempted
    try:
        return _do_import_wmi()
    except Exception as exc:
        if _gencache_heal_attempted or not _is_gencache_failure(exc):
            raise
        _gencache_heal_attempted = True
        dicts = _drop_gencache_dicts()
        try:
            return _do_import_wmi()
        except Exception as exc2:
            raise RuntimeError(
                f"WMI 不可用：pywin32 类型库缓存损坏（{dicts}），自动重建失败。"
                "请删除该文件或它所在的 gen_py 目录后重新启动程序。"
                f"原始错误: {exc2}"
            ) from exc2


def _connections() -> dict[str, object]:
    """当前线程的 命名空间 → WMI 连接 缓存。"""
    conns = getattr(_thread_local, "connections", None)
    if conns is None:
        conns = {}
        _thread_local.connections = conns
    return conns


def get_wmi(namespace: str = _DEFAULT_NAMESPACE):
    """获取当前线程指定命名空间的 WMI 连接（线程本地缓存）。

    默认 root\\cimv2；其他常用命名空间：
    - root\\Microsoft\\Windows\\Storage（MSFT_PhysicalDisk 等）
    """
    conns = _connections()
    conn = conns.get(namespace)
    if conn is None:
        with _init_lock:
            # 双重检查：等待锁期间可能已被本线程创建
            conn = conns.get(namespace)
            if conn is None:
                import pythoncom

                wmi = import_wmi()
                pythoncom.CoInitialize()
                conn = wmi.WMI(namespace=namespace)
                conns[namespace] = conn
    return conn


def get_wmi_namespace(namespace: str):
    """按命名空间获取 WMI 连接（get_wmi 的显式别名，便于调用方阅读）。"""
    return get_wmi(namespace)


def cleanup_com():
    """清理当前线程的 COM 资源（在线程结束前调用）

    注意：不调用 CoUninitialize()，因为 WMI 库内部会创建大量 COM 对象，
    部分对象可能在 gc 之前就被 CoUninitialize 报错。
    线程池线程结束时 OS 会自动清理 COM 状态。
    """
    try:
        import gc

        # 显式释放 WMI 连接对象（含所有命名空间），释放 COM 引用
        conns = getattr(_thread_local, "connections", None)
        if conns is not None:
            conns.clear()
            del _thread_local.connections

        # 强制垃圾回收，尽早释放 COM 接口
        gc.collect()
    except Exception:
        pass


def parse_wmi_datetime(wmi_date_str: str | None) -> str | None:
    """
    将 WMI 时间格式转为可读字符串。
    输入: '20240315102030.123456+480'
    输出: '2024-03-15 10:20:30'

    如果只有日期部分（如 '20240315******.******+***'），输出 '2024-03-15'
    """
    if not wmi_date_str:
        return None

    try:
        # 取前 14 位: YYYYMMDDHHmmss
        date_part = wmi_date_str.split(".")[0]

        if "*" in date_part:
            # 只有日期部分有效
            valid = date_part.replace("*", "")
            if len(valid) >= 8:
                return f"{date_part[:4]}-{date_part[4:6]}-{date_part[6:8]}"
            return None

        if len(date_part) >= 14:
            return (
                f"{date_part[0:4]}-{date_part[4:6]}-{date_part[6:8]} "
                f"{date_part[8:10]}:{date_part[10:12]}:{date_part[12:14]}"
            )
        elif len(date_part) >= 8:
            return f"{date_part[0:4]}-{date_part[4:6]}-{date_part[6:8]}"
        else:
            return wmi_date_str
    except (IndexError, ValueError):
        return wmi_date_str


def parse_wmi_date_only(wmi_date_str: str | None) -> str | None:
    """
    只取日期部分。
    输入: '20240315102030.123456+480'
    输出: '2024-03-15'
    """
    full = parse_wmi_datetime(wmi_date_str)
    if full and len(full) >= 10:
        return full[:10]
    return full
