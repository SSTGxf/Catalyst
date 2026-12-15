"""PID-scoped PresentMon v1 display evidence; never infer display from Present success."""
import argparse
import csv
import json
import math
import statistics
from pathlib import Path

MAX_BYTES = 32 * 1024 * 1024


def _rows(path, required):
    path = Path(path)
    if not path.is_file() or path.stat().st_size > MAX_BYTES:
        raise ValueError("Missing or oversized evidence CSV")
    with path.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream)
        fields = [f.strip().casefold() for f in (reader.fieldnames or [])]
        if not required <= set(fields) or len(fields) != len(set(fields)):
            raise ValueError("Missing or duplicate evidence columns")
        reader.fieldnames = fields
        for row in reader:
            if None in row or any(v is None for v in row.values()):
                raise ValueError("Malformed evidence CSV row")
            yield row


def _positive(value):
    try:
        x = float(value)
        return x if math.isfinite(x) and x > 0 else None
    except (ValueError, TypeError):
        return None


def _flag(value):
    if value not in ("0", "1"):
        raise ValueError("Invalid evidence flag")
    return value == "1"


def _p95(values):
    return sorted(values)[math.ceil(.95 * len(values)) - 1] if values else None


def analyze(csv_path, pid, swap_chain=None):
    """Report each chain separately. Zero-address rows are never attributed to a real chain."""
    if type(pid) is not int or pid <= 0:
        raise ValueError("Expected a positive process ID")
    chains = {}
    required = {"processid", "swapchainaddress", "dropped", "msuntildisplayed", "msbetweendisplaychange"}
    for row in _rows(csv_path, required):
        if int(row["processid"]) != pid:
            continue
        chain = int(row["swapchainaddress"], 16)
        if chain < 0:
            raise ValueError("Invalid swap-chain address")
        dropped = _flag(row["dropped"])
        latency = _positive(row["msuntildisplayed"])
        delta = _positive(row["msbetweendisplaychange"])
        chains.setdefault(chain, []).append((dropped, latency, delta))
    reports = {}
    for chain, rows in chains.items():
        shown = [r for r in rows if not r[0] and r[1] is not None]
        intervals = [r[2] for r in shown if r[2] is not None]
        drops = sum(r[0] for r in rows)
        reports[hex(chain)] = {
            "rows": len(rows), "displayed_count": len(shown), "dropped_count": drops,
            "unknown_count": len(rows) - len(shown) - drops,
            "dropped_fraction": drops / len(rows), "display_intervals": len(intervals),
            "displayed_fps": 1000 / statistics.mean(intervals) if len(intervals) >= 3 else None,
            "display_p95_ms": _p95(intervals),
        }
    selected = None
    real_chains = [c for c in chains if c != 0]
    if swap_chain is not None:
        key = int(swap_chain, 16)
        if key != 0 and key in chains:
            selected = key
    elif len(real_chains) == 1:
        selected = real_chains[0]
    result = reports.get(hex(selected)) if selected is not None else None
    return {"status": "measured" if result and result["displayed_fps"] is not None else "unverified",
            "pid": pid, "selected_chain": hex(selected) if selected is not None else None,
            "chains": reports, "selected": result,
            "limitations": ["ETW display events are not optical scanout proof.",
                            "Zero-address rows are separate and unassigned; no cross-chain aggregation.",
                            "Displayed rate requires at least three positive display-change intervals.",
                            "This does not identify generated-frame content or verify GPU identity."]}


def capture_span(csv_path, pid, swap_chain, *, qpc_frequency=None):
    """Elapsed present-event span for the selected stream, not a duration inferred from FPS."""
    chain=int(swap_chain,16)
    times=[]
    unit=None
    for row in _rows(csv_path,{"processid","swapchainaddress"}):
        if int(row["processid"])!=pid or int(row["swapchainaddress"],16)!=chain:
            continue
        if "qpctime" in row and qpc_frequency is not None:
            if type(qpc_frequency) is not int or qpc_frequency<=0:
                raise ValueError("Invalid QPC frequency")
            scale=qpc_frequency
            times.append(int(row["qpctime"]))
        elif "timeinseconds" in row:
            t=float(row["timeinseconds"])
            if not math.isfinite(t):
                raise ValueError("Invalid ETW timestamp")
            scale=1
            times.append(t)
        else:
            raise ValueError("ETW capture has no supported timestamp")
        if unit is not None and unit!=scale: raise ValueError("Mixed capture time units")
        unit=scale
    if len(times)<2 or any(b<a for a,b in zip(times,times[1:])):
        raise ValueError("Insufficient or unordered capture timestamps")
    return (times[-1]-times[0])/unit


def qpc_frequency():
    import ctypes
    value=ctypes.c_longlong()
    if not ctypes.windll.kernel32.QueryPerformanceFrequency(ctypes.byref(value)) or value.value<=0:
        raise RuntimeError("QPC frequency unavailable")
    return value.value


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--pid", type=int, required=True)
    parser.add_argument("--swap-chain")
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    result = analyze(args.csv, args.pid, args.swap_chain)
    payload = json.dumps(result, indent=2, allow_nan=False) + "\n"
    if args.report:
        with args.report.open("x", encoding="utf-8") as stream:
            stream.write(payload)
    else:
        print(payload, end="")
    return 0 if result["status"] == "measured" else 2


if __name__ == "__main__":
    raise SystemExit(main())
