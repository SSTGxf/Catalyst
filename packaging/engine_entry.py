"""Console worker embedded in the standalone Windows Studio executable."""
import json
import sys
import os
import catalyst
from profiling.gpu.inventory import inventory
from studio.hardware import telemetry

if __name__ == "__main__":
    # Do not make third-party target processes inherit the bundled DLL directory.
    if os.name == "nt" and getattr(sys, "frozen", False):
        import ctypes
        ctypes.windll.kernel32.SetDllDirectoryW(None)
    if sys.argv[1:] == ["--telemetry"]:
        print(json.dumps(telemetry()))
    elif sys.argv[1:] == ["--inventory"]:
        print(json.dumps(inventory()))
    else:
        raise SystemExit(catalyst.main())
