"""Foreground replay with a locally approved sidecar and PID-scoped display capture."""
import hashlib
import os
from pathlib import Path
import subprocess
import time
import uuid
from .session import launch, cleanup, wait_until, executable
from .plan import validate, KEYS
from .windows import Desktop
from .containment import ProcessJobs
from profiling.gpu.display import analyze, capture_span, qpc_frequency
from profiling.gpu.frame_identity import correlate


def file_sha(path):
    with Path(path).open("rb") as stream:
        h=hashlib.sha256()
        for block in iter(lambda:stream.read(1024*1024),b""):
            h.update(block)
        return h.hexdigest()


def stop(proc):
    if proc is not None and proc.poll() is None:
        proc.terminate()
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill();proc.wait(timeout=5)


class StopEvent:
    """A private manual-reset Windows event for graceful producer trace shutdown."""
    def __init__(self):
        import ctypes as c
        from ctypes import wintypes as w
        self.k=c.WinDLL("kernel32",use_last_error=True)
        self.k.CreateEventW.argtypes=[c.c_void_p,w.BOOL,w.BOOL,w.LPCWSTR]
        self.k.CreateEventW.restype=w.HANDLE
        self.k.SetEvent.argtypes=[w.HANDLE];self.k.SetEvent.restype=w.BOOL
        self.k.CloseHandle.argtypes=[w.HANDLE];self.k.CloseHandle.restype=w.BOOL
        self.name="Local\\Catalyst-"+uuid.uuid4().hex
        self.handle=self.k.CreateEventW(None,True,False,self.name)
        if not self.handle: raise OSError(c.get_last_error(),"Cannot create stop event")
    def signal(self):
        if not self.k.SetEvent(self.handle): raise OSError("Cannot signal stop event")
    def close(self):
        self.k.CloseHandle(self.handle)


def run(config,plan,output):
    """Run one locally reviewed pass, not an acceptance decision.

    Sidecar placeholders are whole argv tokens. Windows job assignment is required for process cleanup.
    Input replay and capture require a dedicated unlocked Windows desktop.
    """
    if os.name!="nt": raise RuntimeError("Physical replay requires Windows")
    validate(plan)
    if set(config)!={"game","game_args","game_sha256","sidecar","sidecar_args","sidecar_sha256","presentmon","presentmon_sha256","sidecar_warmup"}:
        raise ValueError("Invalid sidecar configuration")
    game=executable(config["game"]); side=executable(config["sidecar"]); pm=executable(config["presentmon"])
    if len({game.name.casefold(),side.name.casefold(),pm.name.casefold()})!=3:
        raise ValueError("Game, sidecar and PresentMon must have distinct executable names")
    for p,k in ((game,"game_sha256"),(side,"sidecar_sha256"),(pm,"presentmon_sha256")):
        if file_sha(p)!=config[k]: raise ValueError("Executable identity changed: "+p.name)
    argv=config["sidecar_args"]
    if not isinstance(argv,list) or any(not isinstance(a,str) or "\0" in a for a in argv):
        raise ValueError("Invalid sidecar argv")
    if not {"{hwnd}","{trace}"}<=set(argv):
        raise ValueError("Sidecar requires window and trace placeholders")
    warm=config["sidecar_warmup"]
    if type(warm) is not int or not 1<=warm<=plan["warmup_seconds"]:
        raise ValueError("Sidecar warmup must fit replay warmup")
    root=Path(output).resolve();root.mkdir(parents=True,exist_ok=False)
    trace=root/"producer.csv"; raw=root/"presentmon.csv"
    game_proc=side_proc=cap=desk=event=None
    jobs=ProcessJobs()
    try:
        game_proc=launch(game,config["game_args"]);jobs.attach(game_proc)
        desk=Desktop(game_proc.pid);desk.acquire(game_proc)
        wait_until(game_proc,desk,time.monotonic()+plan["startup_seconds"],plan["size"])
        if any(desk.down(k) for k in (*KEYS,1,2)): raise RuntimeError("Release physical controls before replay")
        if "{stop_event}" in argv: event=StopEvent()
        start=time.monotonic()
        timeline=[(e["t"],0,e) for e in plan["events"]]
        timeline.extend([(plan["warmup_seconds"]-warm,1,None),(plan["warmup_seconds"],2,None)])
        for t,kind,e in sorted(timeline,key=lambda x:(x[0],x[1])):
            wait_until(game_proc,desk,start+t,plan["size"])
            if side_proc is not None and side_proc.poll() is not None: raise RuntimeError("Sidecar exited early")
            if time.monotonic()-start-t>.25: raise RuntimeError("Replay missed checkpoint")
            if kind==0: desk.apply(e,plan["size"])
            elif kind==1:
                tokens={"{hwnd}":str(int(desk.hwnd)),"{trace}":str(trace)}
                if event: tokens["{stop_event}"]=event.name
                with (root/"sidecar.log").open("wb") as log:
                    side_proc=subprocess.Popen([str(side),*[tokens.get(a,a) for a in argv]],cwd=side.parent,
                        stdin=subprocess.DEVNULL,stdout=log,stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
                    jobs.attach(side_proc)
            else:
                with (root/"presentmon.log").open("wb") as log:
                    cap=subprocess.Popen([str(pm),"--process_name",game.name,"--process_name",side.name,
                        "--output_file",str(raw),"--session_name","Catalyst-"+uuid.uuid4().hex,
                        "--v1_metrics","--qpc_time","--timed",str(plan["seconds"]-plan["warmup_seconds"]),
                        "--terminate_after_timed","--no_console_stats"],stdin=subprocess.DEVNULL,stdout=log,
                        stderr=subprocess.STDOUT,creationflags=subprocess.CREATE_NO_WINDOW)
                    jobs.attach(cap)
        wait_until(game_proc,desk,start+plan["seconds"],plan["size"])
        deadline=time.monotonic()+15
        while cap.poll() is None:
            if time.monotonic()>deadline: raise RuntimeError("PresentMon timeout")
            if side_proc.poll() is not None: raise RuntimeError("Sidecar exited during capture")
            wait_until(game_proc,desk,time.monotonic()+.05,plan["size"])
        if cap.returncode or side_proc.poll() is not None:
            raise RuntimeError("Capture or sidecar failed")
        # Finish and freeze the producer trace before correlation and hashing.
        graceful=False
        if event:
            event.signal()
            try:
                graceful=side_proc.wait(timeout=15)==0
            except subprocess.TimeoutExpired:
                stop(side_proc)
        else:
            stop(side_proc)
        result={"status":"measured","game":analyze(raw,game_proc.pid),
                "sidecar":correlate(raw,trace,side_proc.pid,content=Path(str(trace)+".content.csv")),
                "limitations":["Single pass; repeatability and adapter selection not verified.",
                               "Windows job-object cleanup enabled; launch-time assignment is not a security sandbox.",
                               "Game replay and sidecar focus require physical qualification."]}
        if result["game"]["status"]!="measured" or result["sidecar"]["status"]!="measured":
            result["status"]="unverified"
        # A short burst of successful frames cannot stand in for a full timed workload.
        seconds=plan["seconds"]-plan["warmup_seconds"]
        result["capture_seconds"]=seconds
        result["graceful_stop"]=graceful
        if not graceful:
            result.update(status="unverified",reason="Producer trace not finalized by a successful graceful stop")
        frequency=qpc_frequency()
        if result["status"]=="measured":
            for key, evidence in (("game",result["game"]),("sidecar",result["sidecar"]["display"])):
                span=capture_span(raw,evidence["pid"],evidence["selected_chain"],qpc_frequency=frequency)
                evidence["capture_span_seconds"]=span
                if not .8*seconds<=span<=1.2*seconds:
                    result["status"]="unverified"
                    result["reason"]=key+" capture span differs from requested duration"
        result["artifacts"]={name:file_sha(root/name) for name in ("presentmon.csv","producer.csv")}
        if (root/"producer.csv.content.csv").is_file():
            result["artifacts"]["producer.csv.content.csv"]=file_sha(root/"producer.csv.content.csv")
        return result
    finally:
        try:
            stop(cap)
            if side_proc is not None and side_proc.poll() is None and event:
                try:
                    event.signal()
                    side_proc.wait(timeout=5)
                except (OSError,subprocess.TimeoutExpired): pass
            stop(side_proc)
        finally:
            if event: event.close()
            try:
                if game_proc is not None: cleanup(game_proc,desk)
            finally:
                jobs.close()
