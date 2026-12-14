"""Execute differential checks before benchmark sampling."""
from pathlib import Path
import subprocess
import tempfile
from decimal import DecimalException
from profiling.base import resolve_argv
from .comparators import COMPARATORS, digest

MAX_BYTES = 64 * 1024 * 1024

def capture(case, cwd, timeout):
    with tempfile.TemporaryDirectory(prefix="catalyst-validation-") as tmp:
        root = Path(tmp).resolve()
        argv = resolve_argv([a.replace("{validation_dir}", str(root)) for a in case["command"]], cwd)
        with tempfile.TemporaryFile() as stdout, tempfile.TemporaryFile() as stderr:
            proc = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL,
                                  stdout=stdout, stderr=stderr, timeout=timeout)
            if proc.returncode:
                stderr.seek(max(0, stderr.tell()-4096))
                raise RuntimeError(f"Validation command returned {proc.returncode}: " +
                                   stderr.read().decode(errors="replace"))
            if case["output"] == "stdout":
                if stdout.tell() > MAX_BYTES:
                    raise ValueError("Validation stdout exceeds 64 MiB")
                stdout.seek(0)
                return stdout.read(MAX_BYTES+1)
        if case["kind"]=="image_sequence":
            from .sequence import capture_directory
            return capture_directory(root,case)
        file = root / case["output"]
        if not file.is_file() or file.is_symlink() or file.resolve() != file:
            raise ValueError("Missing or nonregular validation artifact")
        if file.stat().st_size > MAX_BYTES:
            raise ValueError("Validation artifact exceeds 64 MiB")
        with file.open("rb") as f:
            data = f.read(MAX_BYTES+1)
        if len(data) > MAX_BYTES:
            raise ValueError("Validation artifact exceeds 64 MiB")
        return data

def validate(cases, paths, timeout):
    if not cases:
        return {"status": "not_configured", "passed": None, "cases": []}
    paired = "candidate" in paths
    records = []
    for case in cases:
        row = {"name": case["name"], "kind": case["kind"], "output": case["output"]}
        stage = "baseline"
        try:
            baseline = capture(case, paths["baseline"], timeout)
            row["baseline_sha256"] = digest(baseline)
            # Decode/validate the baseline independently even if candidate output is absent.
            COMPARATORS[case["kind"]](baseline, baseline, case)
            if paired:
                stage = "candidate"
                candidate = capture(case, paths["candidate"], timeout)
                row["candidate_sha256"] = digest(candidate)
                stage = "comparison"
                result = COMPARATORS[case["kind"]](baseline, candidate, case)
                row["metrics"] = result
                row["status"] = "passed" if result["passed"] else "failed"
            else:
                row["status"] = "baseline_captured"
        except (OSError, ValueError, RuntimeError, ImportError, DecimalException,
                RecursionError, subprocess.TimeoutExpired) as exc:
            row.update(status="error", stage=stage, error=str(exc)[-4096:])
        records.append(row)
    failed = any(row["status"] in ("failed", "error") for row in records)
    return {"status": "failed" if failed else "passed" if paired else "baseline_only",
            "passed": False if failed else True if paired else None,
            "cases": records,
            "limitations": ["Checks compare selected outputs, not general program equivalence.",
                            "Reference output comes from the baseline, not an external correctness oracle.",
                            "Only root-process timeout handling is provided; workloads must be trusted."]}
