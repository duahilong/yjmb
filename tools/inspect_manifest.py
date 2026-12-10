import os
import re
import struct

for path in (r"D:\Code-Project\jkmb\dist\HWInfo.exe",
             r"D:\Code-Project\jkmb\dist\HWInfoCLI.exe"):
    data = open(path, "rb").read()
    stat = os.stat(path)
    print(f"{os.path.basename(path)}  size={stat.st_size}  mtime={stat.st_mtime}")
    for token in (b"requireAdministrator", b"asInvoker", b"highestAvailable"):
        print(f"   {token.decode():22} {len(re.findall(token, data))}")
    idx = data.find(b"requestedExecutionLevel")
    if idx != -1:
        print("   manifest 片段:", data[idx:idx + 60].decode("utf-8", "replace"))
    # PE subsystem
    pe = struct.unpack_from("<I", data, 0x3C)[0]
    subsystem = struct.unpack_from("<H", data, pe + 24 + 68)[0]
    print(f"   subsystem={subsystem} ({'GUI' if subsystem == 2 else 'CONSOLE' if subsystem == 3 else '?'})")
    print()
