"""Run instrumented workloads and positive controls in disposable checkouts."""
import hashlib
import os
import re
import subprocess
import tempfile
from profiling.base import resolve_argv

MAX_LOG = 8 * 1024 * 1024
PATTERNS = {
    "asan": r"(?:ERROR|SUMMARY): AddressSanitizer|AddressSanitizer:DEADLYSIGNAL",
    "ubsan": r"runtime error:|UndefinedBehaviorSanitizer:",
    "lsan": r"(?:ERROR|SUMMARY): LeakSanitizer",
    "valgrind": r"ERROR SUMMARY:\s*[1-9][0-9,]* errors|definitely lost:\s*[1-9][0-9,]* bytes",
}
ALL_PATTERNS = list(PATTERNS.values())

def environment(kind):
    env = os.environ.copy()
    # Known options ensure that recovering sanitizers cannot silently pass.
    if kind == "asan":
        env["ASAN_OPTIONS"] = "halt_on_error=1:detect_leaks=0"
    elif kind == "ubsan":
        env["UBSAN_OPTIONS"] = "halt_on_error=1:print_stacktrace=1"
    elif kind == "lsan":
        env["ASAN_OPTIONS"] = "halt_on_error=1:detect_leaks=1"
        env["LSAN_OPTIONS"] = "exitcode=23"
    return env

def execute(argv, cwd, timeout, env):
    with tempfile.TemporaryFile() as log:
        p = subprocess.run(resolve_argv(argv,cwd), cwd=cwd, env=env,
                           stdin=subprocess.DEVNULL, stdout=log,
                           stderr=subprocess.STDOUT, timeout=timeout)
        log.seek(0, os.SEEK_END)
        if log.tell() > MAX_LOG:
            raise ValueError("Diagnostic log exceeds 8 MiB; refusing incomplete scan")
        log.seek(0)
        data = log.read(MAX_LOG+1)
        return p.returncode, data

def evidence(code, data, case):
    text = data.decode("utf-8", errors="replace")
    kind = case["kind"]
    own = (case["error_marker"] in text if kind == "custom"
           else bool(re.search(PATTERNS[kind], text)))
    any_error = own or any(re.search(p,text) for p in ALL_PATTERNS)
    if kind == "asan":
        own = bool(re.search(r"(?:ERROR|SUMMARY): AddressSanitizer",text))
    clean_valgrind = kind != "valgrind" or bool(re.search(r"ERROR SUMMARY:\s*0 errors",text))
    return {"returncode": code, "expected_marker": own, "diagnostic_error": bool(any_error),
            "clean_summary_present": clean_valgrind, "log_sha256": hashlib.sha256(data).hexdigest(),
            "log_bytes": len(data), "log_tail": text[-4096:]}

def diagnose(case, cwd, timeout, run):
    for argv in case["build"]:
        run(argv, cwd, timeout)
    env = environment(case["kind"])
    # Probe must demonstrate the expected diagnostic on this revision/toolchain.
    probe = evidence(*execute(case["probe"],cwd,timeout,env),case)
    if probe["returncode"] == 0 or not probe["expected_marker"]:
        return {"passed": False, "reason": "positive control did not report expected nonzero diagnostic", "probe": probe}
    result = evidence(*execute(case["command"],cwd,timeout,env),case)
    passed = result["returncode"] == 0 and not result["diagnostic_error"] and result["clean_summary_present"]
    return {"passed": passed, "probe": probe, "workload": result,
            "reason": "clean configured workload" if passed else "diagnostic error, nonzero exit or missing clean summary"}
