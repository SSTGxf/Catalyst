"""Best-effort OS inventory. Vulkan capabilities are emitted by native producers."""
import json
from pathlib import Path
import platform
import subprocess

def linux_cards(root=Path("/sys/class/drm")):
    rows=[]
    for card in sorted(root.glob("card[0-9]*")):
        if not card.name[4:].isdigit():
            continue
        dev=card/"device"
        if not dev.is_dir():
            continue
        def read(name):
            try:
                return (dev/name).read_text().strip()
            except OSError:
                return None
        rows.append({"adapter":card.name,"pci_address":dev.resolve().name,
                     "vendor_id":read("vendor"),"device_id":read("device"),
                     "driver":(dev/"driver").resolve().name if (dev/"driver").exists() else None,
                     "vram_total_bytes":int(read("mem_info_vram_total")) if (read("mem_info_vram_total") or "").isdigit() else None})
    return rows

def inventory():
    try:
        system=platform.system()
        if system=="Linux":
            rows=linux_cards()
            backend="linux_drm"
        elif system=="Windows":
            cmd="Get-CimInstance Win32_VideoController | Select-Object Name,PNPDeviceID,DriverVersion | ConvertTo-Json -Compress"
            p=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",cmd],
                             capture_output=True,text=True,timeout=20,check=True)
            obj=json.loads(p.stdout) if p.stdout.strip() else []
            rows=obj if isinstance(obj,list) else [obj]
            backend="windows_cim"
        else:
            return {"status":"unsupported","devices":[]}
        return {"status":"ok" if rows else "unavailable","backend":backend,"devices":rows,
                "limitations":["OS inventory is not Vulkan adapter enumeration or proof of API support.",
                               "Windows CIM identities do not automatically map to PDH LUIDs."]}
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        return {"status":"unavailable","devices":[],"error":str(exc)[-2048:]}
