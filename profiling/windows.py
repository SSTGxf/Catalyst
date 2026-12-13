"""Native Windows sampled CPU recording and explicit WPA CSV attribution."""
import csv
import math
import os
from pathlib import Path
import platform
import shutil
import subprocess
import tempfile
import time
import uuid
from .base import resolve_argv

def rank_samples(path, pid, columns):
    """Rank flat, disjoint leaf rows for the root process; never sum stack totals."""
    totals = {}
    matched = 0
    with Path(path).open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        if not reader.fieldnames or not set(columns.values()) <= set(reader.fieldnames):
            raise ValueError("WPA CSV lacks configured columns")
        for row in reader:
            raw_pid = row[columns["pid"]].strip()
            if not raw_pid.isdecimal():
                raise ValueError("PID column must contain plain numeric process IDs")
            if int(raw_pid) != pid:
                continue
            weight = float(row[columns["weight"]])
            if not math.isfinite(weight) or weight < 0:
                raise ValueError("Invalid sampled CPU weight")
            module = row[columns["module"]].strip()
            function = row[columns["function"]].strip()
            if not module or not function:
                raise ValueError("Expected flat leaf rows with module and function")
            key = module, function
            totals[key] = totals.get(key, 0) + weight
            matched += 1
    total = sum(totals.values())
    if not math.isfinite(total):
        raise ValueError("Sample weight overflow")
    ranked = [{"module": m, "function": fn, "weight": w,
               "share": w/total if total else None,
               "symbol_status": "unverified"}
              for (m,fn),w in sorted(totals.items(), key=lambda item: -item[1])]
    return {"status": "ok" if total else "insufficient_samples",
            "root_pid": pid, "matching_rows": matched, "total_weight": total,
            "functions": ranked, "limitations": [
                "Requires a trusted flat leaf-only WPA export; nested or subtotal rows invalidate shares.",
                "Weights are in the configured CSV's units, not necessarily seconds.",
                "Root PID only; child processes excluded. PID reuse and symbol resolution are not independently verified.",
                "Sample share is descriptive, not a guaranteed optimization opportunity."]}

def invoke(argv, timeout, cwd=None):
    result = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            timeout=timeout, check=False)
    if result.returncode:
        raise RuntimeError(f"{argv[0]} failed ({result.returncode}): " +
                           result.stdout[-8192:].decode(errors="replace"))

def find_tool(name):
    path = shutil.which(name)
    if path:
        return path
    for root in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if root:
            candidate = Path(root)/"Windows Kits"/"10"/"Windows Performance Toolkit"/name
            if candidate.is_file():
                return str(candidate)
    raise RuntimeError(f"{name} unavailable; install Windows Performance Toolkit")

class WindowsProfiler:
    name = "wpr_cpu"

    def __init__(self, directory, export=None):
        self.directory = Path(directory).resolve()
        self.export = export

    def collect(self, argv, cwd, timeout):
        if platform.system() != "Windows":
            raise RuntimeError("WPR is supported only on Windows")
        wpr = find_tool("wpr.exe")
        exporter = find_tool("wpaexporter.exe") if self.export else None
        self.directory.mkdir(parents=True, exist_ok=False)
        trace = self.directory/"cpu.etl"
        session = "Catalyst" + uuid.uuid4().hex
        suffix = ["-instancename", session]
        argv = resolve_argv(argv, cwd)
        active = False
        try:
            invoke([wpr, "-start", "CPU", "-filemode", *suffix], 60)
            active = True
            with tempfile.TemporaryFile() as out:
                start = time.monotonic()
                proc = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                                        stdout=out, stderr=subprocess.STDOUT)
                try:
                    proc.wait(timeout=timeout)
                except BaseException:
                    if proc.poll() is None:
                        proc.kill()
                        proc.wait()
                    raise
                elapsed = time.monotonic()-start
                if proc.returncode:
                    out.seek(max(0, out.tell()-8192))
                    raise RuntimeError("Native profile workload failed: " + out.read().decode(errors="replace"))
            invoke([wpr, "-stop", str(trace), *suffix], max(120, timeout))
            active = False
        finally:
            if active:
                try:
                    invoke([wpr, "-cancel", *suffix], 60)
                except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
                    raise RuntimeError(f"WPR cleanup failed for session {session}; cancel this named session manually") from exc
        if not trace.is_file() or not trace.stat().st_size:
            raise RuntimeError("WPR produced no trace")
        result = {"backend": self.name, "status": "trace_captured",
                  "trace": str(trace), "root_pid": proc.pid,
                  "instrumented_wall_seconds": elapsed,
                  "limitations": ["System-wide trace may contain private process information.",
                                  "Requires elevated access on many systems; workload inherits caller privileges.",
                                  "Only the root workload is managed; descendant containment is not provided.",
                                  "Keep matching binaries and PDBs for later symbol resolution."]}
        if self.export:
            outdir = self.directory/"csv"
            outdir.mkdir()
            invoke([exporter, "-i", str(trace), "-profile", self.export["profile"],
                    "-outputfolder", str(outdir), "-symbols"], max(timeout, 180), cwd=cwd)
            csv_path = outdir/self.export["csv_name"]
            if not csv_path.is_file():
                raise RuntimeError("Expected WPA export not found: " + str(csv_path))
            result["attribution"] = rank_samples(csv_path, proc.pid, self.export["columns"])
            result["status"] = result["attribution"]["status"]
            result["csv"] = str(csv_path)
        return result
