"""Record and replay finite game workloads; separate timing and image passes."""
import os
import subprocess
import time
import uuid
from pathlib import Path
from .plan import KEYS,BUTTONS,MAX_EVENTS,validate,save,load
from .windows import Desktop

def executable(path):
    p=Path(path).resolve()
    if not p.is_file() or p.suffix.lower()!=".exe": raise ValueError("Select the actual game EXE, not its launcher")
    return p

def launch(exe,args):
    if os.name!="nt": raise RuntimeError("CAR requires Windows")
    exe=executable(exe)
    if not isinstance(args,list) or any(not isinstance(a,str) or "\0" in a for a in args):
        raise ValueError("Invalid game arguments")
    return subprocess.Popen([str(exe),*args],cwd=exe.parent,stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def cleanup(proc,desk):
    if desk:
        desk.release()
        if proc.poll() is None: desk.close()
    if proc.poll() is None:
        try: proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try: proc.wait(timeout=5)
            except subprocess.TimeoutExpired: proc.kill(); proc.wait(timeout=5)

def wait_until(proc,desk,end,size=None):
    while time.monotonic()<end:
        if proc.poll() is not None: raise RuntimeError("Game exited during workload")
        b=desk.bounds()
        if size is not None and list(b[2:])!=size: raise RuntimeError("Game client resized")
        time.sleep(min(.01,max(0,end-time.monotonic())))

def record(exe,args,path,seconds=30,warmup=10,startup=5):
    if type(seconds) is not int or not 5<=seconds<=180 or type(warmup) is not int or not 0<=warmup<=seconds-3 or type(startup) is not int or not 1<=startup<=60:
        raise ValueError("Invalid recording duration")
    if Path(path).exists(): raise ValueError("Recording already exists")
    proc=launch(exe,args); desk=None
    try:
        desk=Desktop(proc.pid); desk.acquire(proc)
        print("Recording begins after startup delay; release all keys. F12 aborts.",flush=True)
        wait_until(proc,desk,time.monotonic()+startup)
        b=desk.bounds(); size=list(b[2:])
        controls=[("key",k,k) for k in KEYS]+[("button",name,k) for name,k in zip(BUTTONS,(1,2))]
        if any(desk.down(k) for _,_,k in controls): raise RuntimeError("Release all supported controls before recording")
        held=set(); events=[]; last_cursor=None
        start=time.monotonic()
        while time.monotonic()-start<seconds:
            if proc.poll() is not None: raise RuntimeError("Game exited during recording")
            b=desk.bounds()
            if list(b[2:])!=size: raise RuntimeError("Game client resized")
            t=round(time.monotonic()-start,4)
            if t>=seconds: break
            cursor=desk.cursor(b)
            if cursor is not None and cursor!=last_cursor:
                events.append({"t":t,"kind":"move","x":cursor[0],"y":cursor[1]})
                last_cursor=cursor
            for kind,code,k in controls:
                down=desk.down(k); ident=(kind,code)
                if down!=(ident in held):
                    if kind=="button" and down and cursor is None: raise RuntimeError("Mouse click outside target client")
                    events.append({"t":t,"kind":kind,"code":code,"down":down})
                    if down: held.add(ident)
                    else: held.remove(ident)
            if len(events)>MAX_EVENTS-len(controls): raise RuntimeError("Recording exceeded event budget")
            time.sleep(.02)
        for kind,code in sorted(held):
            events.append({"t":seconds,"kind":kind,"code":code,"down":False})
        points=[round(warmup+(seconds-warmup)*p,3) for p in (.25,.5,.75)]
        plan=validate({"schema_version":1,"seconds":seconds,"warmup_seconds":warmup,"startup_seconds":startup,
                       "size":size,"events":events,"checkpoints":points})
        save(path,plan)
        return plan
    finally: cleanup(proc,desk)

def replay(exe,args,plan,*,presentmon=None,csv=None,frames=None,contain=False):
    validate(plan)
    if bool(presentmon)!=bool(csv): raise ValueError("PresentMon and CSV must be paired")
    if presentmon and frames: raise ValueError("Capture frames in a separate pass")
    if csv and Path(csv).exists(): raise ValueError("CSV already exists")
    if frames: Path(frames).mkdir(parents=True,exist_ok=False)
    pm=executable(presentmon) if presentmon else None
    from .containment import ProcessJobs
    jobs=ProcessJobs()
    proc=launch(exe,args); desk=None; capture=None
    try:
        if contain: jobs.attach(proc)
        desk=Desktop(proc.pid); desk.acquire(proc)
        wait_until(proc,desk,time.monotonic()+plan["startup_seconds"],plan["size"])
        if any(desk.down(k) for k in (*KEYS,1,2)): raise RuntimeError("Release physical controls before replay")
        start=time.monotonic()
        events=list(plan["events"])
        timeline=[(e["t"],0,e) for e in events]
        if frames:
            timeline.extend((t,1,i) for i,t in enumerate(plan["checkpoints"],1))
        if pm:
            timeline.append((plan["warmup_seconds"],2,None))
        timeline.sort(key=lambda x:(x[0],x[1]))
        for t,kind,item in timeline:
            wait_until(proc,desk,start+t,plan["size"])
            if time.monotonic()-start-t>.25: raise RuntimeError("Replay timing missed checkpoint by >250 ms")
            if kind==0: desk.apply(item,plan["size"])
            elif kind==1: desk.screenshot(plan["size"]).save(Path(frames)/f"frame_{item:03}.png")
            else:
                capture=subprocess.Popen([str(pm),"--process_id",str(proc.pid),"--output_file",str(Path(csv).absolute()),
                    "--session_name","Catalyst-CAR-"+uuid.uuid4().hex,"--v1_metrics","--timed",
                    str(plan["seconds"]-plan["warmup_seconds"]),"--terminate_after_timed","--no_console_stats"],
                    stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
                    creationflags=subprocess.CREATE_NO_WINDOW)
                if contain: jobs.attach(capture)
        wait_until(proc,desk,start+plan["seconds"],plan["size"])
        if capture:
            deadline=time.monotonic()+10
            while capture.poll() is None:
                if time.monotonic()>deadline: raise RuntimeError("PresentMon did not finish")
                wait_until(proc,desk,time.monotonic()+.05,plan["size"])
            if capture.returncode or not Path(csv).is_file() or not Path(csv).stat().st_size:
                raise RuntimeError("PresentMon capture failed")
        return {"status":"completed","pid":proc.pid,"recorded_seconds":plan["seconds"],"frames":len(plan["checkpoints"]) if frames else 0}
    finally:
        try:
            if capture and capture.poll() is None:
                capture.kill(); capture.wait(timeout=5)
            cleanup(proc,desk)
        finally:
            jobs.close()
