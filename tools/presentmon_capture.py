"""Run a trusted, deterministic game benchmark with a PID-scoped PresentMon capture."""
import argparse
import os
from pathlib import Path
import subprocess
import time
import uuid

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--presentmon",required=True,help="Absolute path to a compatible PresentMon console executable")
    p.add_argument("--csv",required=True)
    p.add_argument("--seconds",type=int,default=30)
    p.add_argument("--delay",type=int,default=5)
    p.add_argument("--exit-timeout",type=int,default=60)
    p.add_argument("workload",nargs=argparse.REMAINDER)
    a=p.parse_args()
    if os.name!="nt":
        p.error("Live ETW PresentMon capture requires Windows")
    pm=Path(a.presentmon)
    dest=Path(a.csv).absolute()
    cmd=a.workload[1:] if a.workload[:1]==["--"] else a.workload
    if not pm.is_absolute() or not pm.is_file() or not cmd or dest.exists():
        p.error("Provide an absolute PresentMon path, new CSV destination and workload argv")
    if not 1<=a.seconds<=600 or not 0<=a.delay<=300 or not 1<=a.exit_timeout<=600:
        p.error("Invalid duration")
    # The executable must own the swapchain itself (not a launcher that spawns
    # a different process). The benchmark must exit normally after capture.
    exe=Path(cmd[0])
    if not exe.is_absolute():
        exe=(Path.cwd()/exe).absolute()
    if not exe.is_file():
        p.error("Workload executable not found")
    game=None
    capture=None
    try:
        game=subprocess.Popen([str(exe),*cmd[1:]],stdin=subprocess.DEVNULL)
        capture=subprocess.Popen([str(pm),"--process_id",str(game.pid),"--output_file",str(dest),
                                  "--session_name","Catalyst-"+uuid.uuid4().hex,"--v1_metrics","--delay",str(a.delay),"--timed",str(a.seconds),
                                  "--terminate_after_timed","--no_console_stats"],stdin=subprocess.DEVNULL)
        deadline=time.monotonic()+a.delay+a.seconds+30
        while capture.poll() is None:
            if game.poll() is not None:
                raise RuntimeError("Benchmark exited before capture finished")
            if time.monotonic()>=deadline:
                raise RuntimeError("PresentMon capture timed out")
            time.sleep(.1)
        if capture.returncode or not dest.is_file() or dest.stat().st_size==0:
            raise RuntimeError("PresentMon failed or produced no CSV")
        if game.wait(timeout=a.exit_timeout):
            raise RuntimeError("Benchmark returned nonzero")
        return 0
    finally:
        for proc in (capture,game):
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()

if __name__=="__main__":
    raise SystemExit(main())
