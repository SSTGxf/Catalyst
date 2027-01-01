#!/usr/bin/env python3
"""Catalyst-controlled Project Momentum V2.2 physical campaign.

Genesis Phase II Division II copy. The original at
D:\\MomentumV22\\Catalyst\\momentum_campaign.py is preserved untouched;
this worktree copy carries one lifecycle fix, proven by synthetic tests
that never instantiate the physical campaign: the final report is written
on failure as well as success, and the closing checkpoint records the
real outcome instead of always claiming "complete". Previously
final_report() ran only on the success path, the finally block
checkpointed "complete" after failures, and main()'s exception handler
wrote no report. No launch, benchmark, clock, voltage, power, driver, or
VBIOS behaviour is changed.

This module is deliberately narrow: it controls one GTX 570, one installed
Skate 2 package, one deterministic keyboard-emulated controller route, and a
bounded set of Catalyst candidates.  A candidate is either an optimization
configuration or a source patch applied on the dedicated Skate branch,
compiled, correctness checked, benchmarked in game, then rolled back unless
it is the preserved best candidate.  No clocks, voltage, power, driver, or
VBIOS settings are touched.
"""
import argparse, base64, ctypes, csv, hashlib, json, os, shutil, signal, subprocess, sys, time
from pathlib import Path

ROOT = Path(r"D:\MomentumV22")
CATALYST = ROOT / "Catalyst"
SKATE = ROOT / "Skate2"
GAME = Path(r"D:\Skate2-PC-v0.1.1-Windows-x64")
STATE = ROOT / "campaign"
START_COMMIT = "7db83ef9f3fce0c05cb25bc85b9febbd311f0e19"
MAX_TEMP_C = 90  # abort candidate; 95 is campaign halt in temp_gate
# MnK mapping from rexglue: Space=A, Return=Start, WASD=left stick,
# arrows=right stick, E=RT (push), Q=LT, L=X, P=Y, Semicolon=A.
VK = {"space":0x20,"return":0x0D,"w":0x57,"a":0x41,"s":0x53,"d":0x44,
      "up":0x26,"down":0x28,"left":0x25,"right":0x27,"e":0x45,"q":0x51,
      "l":0x4C,"p":0x50,"esc":0x1B,"tab":0x09,"backspace":0x08}

class GameDied(RuntimeError):
    """Game process exited during route; partial telemetry is invalid."""
    def __init__(self,pid,elapsed,exit_code=None):
        self.pid=pid; self.elapsed=elapsed; self.exit_code=exit_code
        super().__init__(f"game died pid={pid} after {elapsed:.1f}s exit_code={exit_code}")

def pid_alive(pid):
    """Return (alive, exit_code) via Win32, no external deps."""
    if not pid: return False,None
    k=ctypes.windll.kernel32
    h=k.OpenProcess(0x1000,False,int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h: return False,None
    try:
        code=ctypes.c_ulong(0)
        if not k.GetExitCodeProcess(h,ctypes.byref(code)): return False,None
        return code.value==259, (None if code.value==259 else code.value)  # STILL_ACTIVE
    finally: k.CloseHandle(h)

def force_foreground(pid):
    """Bring game window foreground despite Windows foreground lock.
    AttachThreadInput to foreground+target threads, Alt tap, SetForegroundWindow."""
    u=ctypes.windll.user32; k=ctypes.windll.kernel32
    found=[]
    CB=ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    def cb(hwnd,_):
        wpid=ctypes.c_ulong(0); u.GetWindowThreadProcessId(hwnd,ctypes.byref(wpid))
        if wpid.value==pid and u.IsWindowVisible(hwnd):
            rect=ctypes.create_string_buffer(16); u.GetClientRect(hwnd,rect)
            import struct; l,t,r,b=struct.unpack("iiii",rect.raw)
            if (r-l)*(b-t)>=4096: found.append(((r-l)*(b-t),hwnd))
        return True
    u.EnumWindows(CB(cb),0)
    if not found: return False
    hwnd=max(found)[1]
    fg=u.GetForegroundWindow()
    fg_thread=u.GetWindowThreadProcessId(fg,None) if fg else 0
    tgt_thread=u.GetWindowThreadProcessId(hwnd,None)
    cur=k.GetCurrentThreadId()
    attached=[]
    for th in (fg_thread,tgt_thread):
        if th and th!=cur and u.AttachThreadInput(cur,th,True): attached.append(th)
    try:
        # Alt tap unlocks foreground setting in many cases.
        u.keybd_event(0x12,0,0,0); u.keybd_event(0x12,0,2,0)
        u.ShowWindow(hwnd,9)  # SW_RESTORE
        u.SetWindowPos(hwnd,0,200,141,1280,720,0x0040)  # SWP_SHOWWINDOW, known bounds
        u.BringWindowToTop(hwnd)
        ok=u.SetForegroundWindow(hwnd)
        u.SetFocus(hwnd)
    finally:
        for th in attached: u.AttachThreadInput(cur,th,False)
    time.sleep(0.5)
    return u.GetForegroundWindow()==hwnd

def now(): return time.strftime("%Y-%m-%dT%H:%M:%S%z")
def sha(p):
    h=hashlib.sha256()
    with open(p,'rb') as f:
        for b in iter(lambda:f.read(1<<20),b''): h.update(b)
    return h.hexdigest()
def atomic_json(path,obj):
    path.parent.mkdir(parents=True,exist_ok=True)
    tmp=path.with_suffix(path.suffix+".tmp")
    tmp.write_text(json.dumps(obj,indent=2),encoding="utf-8")
    os.replace(tmp,path)
def log(msg):
    STATE.mkdir(parents=True,exist_ok=True)
    line=f"{now()} {msg}"
    print(line,flush=True)
    with open(STATE/"campaign.log","a",encoding="utf-8") as f:f.write(line+"\n")
def run(cmd,cwd=None,timeout=None,check=False):
    log("RUN "+" ".join(map(str,cmd)))
    p=subprocess.run(cmd,cwd=cwd,text=True,capture_output=True,timeout=timeout)
    if p.stdout: log(p.stdout[-4000:])
    if p.stderr: log("STDERR "+p.stderr[-4000:])
    if check and p.returncode: raise RuntimeError(f"command failed {p.returncode}: {cmd}")
    return p

class NVTemp:
    def __init__(self):
        self.ok=False; self.temp=None; self.name=None
        try:
            nv=ctypes.WinDLL(r"C:\Windows\System32\nvapi64.dll")
            q=nv.nvapi_QueryInterface; q.argtypes=[ctypes.c_uint32]; q.restype=ctypes.c_void_p
            def fn(i,rt,*a): return ctypes.WINFUNCTYPE(rt,*a)(q(i))
            if fn(0x0150E828,ctypes.c_int)()!=0: return
            enum=fn(0xE5AC921F,ctypes.c_int,ctypes.POINTER(ctypes.c_void_p),ctypes.POINTER(ctypes.c_uint32))
            handles=(ctypes.c_void_p*64)(); count=ctypes.c_uint32()
            if enum(handles,ctypes.byref(count))!=0 or not count.value: return
            self.handle=handles[0]
            namefn=fn(0xCEEE8E9F,ctypes.c_int,ctypes.c_void_p,ctypes.c_char_p)
            buf=ctypes.create_string_buffer(64); namefn(self.handle,buf); self.name=buf.value.decode(errors="replace")
            self.thermal=fn(0xE3640A56,ctypes.c_int,ctypes.c_void_p,ctypes.c_uint32,ctypes.c_void_p)
            self.ok=True; self.read()
        except Exception as e: log(f"NVAPI unavailable: {e}")
    def read(self):
        if not self.ok: return None
        buf=ctypes.create_string_buffer(68)
        ctypes.cast(buf,ctypes.POINTER(ctypes.c_uint32))[0]=68|(1<<16)
        if self.thermal(self.handle,0,buf)!=0: return None
        words=[ctypes.cast(buf,ctypes.POINTER(ctypes.c_int32))[i] for i in range(7)]
        # version,count,controller,defaultMin,defaultMax,current,target
        self.temp=words[5]
        return self.temp

def hardware():
    ps=r"""
$cpu=Get-CimInstance Win32_Processor|Select-Object -First 1 Name
$gpus=@(Get-CimInstance Win32_VideoController|Select-Object Name,DriverVersion,PNPDeviceID,Status)
$mem=(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
$mr=@(Get-Process|Where-Object {$_.ProcessName -match 'Mem Reduct|memreduct'}|Select-Object ProcessName,Id)
[ordered]@{host=$env:COMPUTERNAME;user=$env:USERNAME;cpu=$cpu.Name;ram_bytes=$mem;gpus=$gpus;mem_reduct=$mr}|ConvertTo-Json -Depth 5
"""
    p=subprocess.run(["powershell","-NoProfile","-Command",ps],text=True,capture_output=True,timeout=60)
    data=json.loads(p.stdout)
    nv=NVTemp(); data["nvapi_name"]=nv.name; data["gtx570_temp_c"]=nv.read()
    names=[g["Name"] for g in data["gpus"]]
    data["gtx570_present"]=any("GTX 570" in n for n in names)
    data["rx5700xt_present"]=any("RX 5700 XT" in n for n in names)
    data["mem_reduct_running"]=bool(data["mem_reduct"])
    return data

def score(m):
    """Multi-objective score, higher better. Correctness gates are outside."""
    if not m: return -1e18
    guest=m.get("guest_fps",0); low1=m.get("low_1",0); low01=m.get("low_01",0)
    gpu=m.get("gpu_ms",999); peak=m.get("peak_adapter_mib",9999); ev=m.get("evictions",0)
    stall=m.get("max_ms",99999); upload=m.get("upload_cpu_ms_per_frame",99); resolve=m.get("resolve_ms",99)
    return (guest*3 + low1*4 + low01*2 - gpu*2 - max(0,peak-1000)*0.05
            - min(ev,20000)*0.002 - min(stall,10000)*0.01 - upload*5 - resolve*2)

def parse_telemetry(path):
    d=json.loads(Path(path).read_text(encoding="utf-8-sig"))
    g=d.get("guest_frame_time",{}); gpu=d.get("gpu_time",{}); parts=d.get("gpu_time_parts",{})
    totals=d.get("totals",{}); maximum=d.get("maximum",{}); rates=d.get("session_rates",{})
    frames=max(1,d.get("total_frames",1))
    return {
      "adapter":d.get("properties",{}).get("adapter"),
      "device_id":d.get("properties",{}).get("adapter_device_id"),
      "driver":d.get("properties",{}).get("driver_version"),
      "feature_level":d.get("properties",{}).get("feature_level"),
      "native_2x_msaa":d.get("properties",{}).get("native_2x_msaa"),
      "fsr":d.get("properties",{}).get("fsr"),
      "build":d.get("properties",{}).get("build"),
      "optimizations":d.get("properties",{}).get("optimizations"),
      "guest_fps":g.get("average_fps"),"low_1":g.get("low_1_percent_fps"),
      "low_01":g.get("low_0_1_percent_fps"),"guest_avg_ms":g.get("average_ms"),
      "p50_ms":g.get("p50_ms"),"p95_ms":g.get("p95_ms"),"p99_ms":g.get("p99_ms"),
      "max_ms":g.get("max_ms"),"frames":d.get("total_frames"),
      "duration_s":g.get("duration_seconds"),
      "present_fps":rates.get("present_submit_fps"),
      "unique_present_fps":rates.get("unique_present_submit_fps"),
      "repeat_present_fps":rates.get("repeat_submit_fps"),
      "gpu_ms":gpu.get("average_ms"),"resolve_ms":parts.get("resolve_average_ms"),
      "transfer_ms":parts.get("transfer_average_ms"),
      "texture_load_ms":parts.get("texture_load_average_ms"),
      "peak_adapter_mib":(maximum.get("adapter_memory_used_bytes") or 0)/1048576,
      "peak_texture_mib":(maximum.get("texture_bytes") or 0)/1048576,
      "buffer_mib":(maximum.get("buffer_bytes") or 0)/1048576,
      "evictions":totals.get("texture_evictions"),"failed_draws":totals.get("failed_draws"),
      "upload_cpu_ms_per_frame":(totals.get("upload_cpu_ns") or 0)/frames/1e6,
      "draw_cpu_ms_per_frame":(totals.get("draw_cpu_ns") or 0)/frames/1e6,
      "resident_reused":totals.get("resident_edram_tiles_reused"),
      "resident_requested":totals.get("resident_edram_tiles_requested"),
      "staging_fallbacks":totals.get("staging_busy_fallbacks"),
      "input_width":d.get("last",{}).get("presentation_input_width"),
      "input_height":d.get("last",{}).get("presentation_input_height"),
    }

# Screen-state vision, validated on real 1280x720 screenshots from SSTGxf.
# Press START: template MAD of logo/text crop (observed 7.8-9.9 on Press START,
# >32 on intro/loading/gameplay). Main menu: yellow "Main Menu" top-left
# (0.091 vs 0.0 elsewhere) + white Continue Career row. Gameplay: orange HUD
# minimap icons top-right (0.008-0.019 vs 0.0 elsewhere). Loading: yellow
# Loading icon bottom-right on dark frame.
PRESS_TEMPLATE=base64.b64decode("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")
def classify_screen(im):
    """im: PIL RGB 1280x720. Returns (state, confidence_dict)."""
    if im.size!=(1280,720):
        im=im.resize((1280,720))
    def frac(box,pred):
        px=list(im.crop(box).getdata())
        return sum(1 for q in px if pred(q))/len(px)
    hud_orange=frac((950,60,1180,290),lambda q:q[0]>180 and 80<q[1]<180 and q[2]<100)
    menu_yellow=frac((80,40,260,90),lambda q:q[0]>150 and q[1]>130 and q[2]<130)
    continue_white=frac((640,210,840,250),lambda q:min(q)>150)
    xbox_white=frac((640,250,780,285),lambda q:min(q)>150)
    load_yellow=frac((1040,500,1200,660),lambda q:q[0]>150 and q[1]>120 and q[2]<120)
    sig=list(im.convert("L").crop((380,200,950,450)).resize((64,32)).getdata())
    press_mad=sum(abs(a-b) for a,b in zip(sig,PRESS_TEMPLATE))/len(sig)
    mean=sum(im.convert("L").resize((160,90)).getdata())/14400
    conf={"hud_orange":round(hud_orange,4),"menu_yellow":round(menu_yellow,4),
          "continue_white":round(continue_white,4),"xbox_white":round(xbox_white,4),
          "load_yellow":round(load_yellow,4),"press_mad":round(press_mad,1),"mean":round(mean,1)}
    if hud_orange>0.005: return "gameplay",conf
    if menu_yellow>0.02:
        return ("menu_continue" if continue_white>0.03 and continue_white>xbox_white*3 else "menu_other"),conf
    if press_mad<15: return "press_start",conf
    if load_yellow>0.008 and mean<75: return "loading",conf
    if mean<5: return "black_transition",conf
    return "unknown",conf

def csv_window_metrics(csv_path,start_s):
    """Gameplay-window metrics from per-frame telemetry CSV, time_s>=start_s."""
    rows=[]
    with open(csv_path,encoding="utf-8-sig") as f:
        for r in csv.DictReader(f):
            try: t=float(r.get("time_s") or 0)
            except Exception: continue
            if t>=start_s: rows.append(r)
    if len(rows)<60: return None
    def col(name):
        out=[]
        for r in rows:
            try: out.append(float(r.get(name) or 0))
            except Exception: out.append(0.0)
        return out
    frame_ms=sorted(col("frame_ms")); n=len(rows)
    dur=float(rows[-1]["time_s"])-float(rows[0]["time_s"])
    def pct(p): return frame_ms[min(n-1,int(p*n))]
    def low(frac):
        k=max(1,int(frac*n)); worst=frame_ms[-k:]
        return 1000.0/(sum(worst)/len(worst)) if worst and sum(worst)>0 else 0
    return {"frames":n,"duration_s":dur,"guest_fps":n/dur if dur>0 else 0,
      "low_1":low(0.01),"low_01":low(0.001),"guest_avg_ms":sum(frame_ms)/n,
      "p50_ms":pct(0.50),"p95_ms":pct(0.95),"p99_ms":pct(0.99),"max_ms":frame_ms[-1],
      "gpu_ms":sum(col("gpu_ms"))/n,"resolve_ms":sum(col("gpu_resolve_ms"))/n,
      "transfer_ms":sum(col("gpu_transfer_ms"))/n,
      "peak_adapter_mib":max(col("adapter_memory_used_bytes"))/1048576,
      "evictions":int(sum(col("texture_evictions"))),"failed_draws":int(sum(col("failed_draws"))),
      "upload_cpu_ms_per_frame":sum(col("upload_cpu_ns"))/n/1e6,
      "resident_reused":int(sum(col("resident_edram_tiles_reused"))),
      "present_fps":sum(col("presents_submitted"))/dur if dur>0 else 0,
      "repeat_present_fps":sum(col("presents_of_repeated_guest_frames"))/dur if dur>0 else 0}

class Campaign:
    def __init__(self,mode,seconds):
        self.mode=mode; self.budget=seconds; self.start=time.time(); self.deadline=self.start+seconds
        self.nv=NVTemp(); self.history=[]; self.best=None; self.failures=0; self.consecutive_failures=0
        STATE.mkdir(parents=True,exist_ok=True)
        self.checkpoint_path=STATE/"checkpoint.json"
        self.orig_dlls={}
        for n in ("rexruntime.dll","rexgpu-xenos.dll"):
            p=GAME/n; self.orig_dlls[n]=sha(p) if p.exists() else None
        self.sleep_saved=None
    def remaining(self): return max(0,self.deadline-time.time())
    def checkpoint(self,phase,extra=None):
        obj={"updated":now(),"mode":self.mode,"phase":phase,"start_epoch":self.start,
             "deadline_epoch":self.deadline,"remaining_s":self.remaining(),
             "best":self.best,"history_count":len(self.history),"failures":self.failures,
             "gtx570_temp_c":self.nv.read(),"orig_dll_sha256":self.orig_dlls}
        if extra: obj.update(extra)
        atomic_json(self.checkpoint_path,obj)
        atomic_json(STATE/"leaderboard.json",sorted(self.history,key=lambda x:(x.get("score") if x.get("score") is not None else -1e18),reverse=True))
        with open(STATE/"leaderboard.csv","w",newline="",encoding="utf-8") as f:
            w=csv.writer(f); w.writerow(["candidate","phase","score","guest_fps","low_1","low_01","gpu_ms","peak_mib","evictions","failed_draws","accepted","reason"])
            for h in sorted(self.history,key=lambda x:(x.get("score") if x.get("score") is not None else -1e18),reverse=True):
                m=h.get("metrics") or {}
                w.writerow([h.get("candidate"),h.get("phase"),h.get("score"),m.get("guest_fps"),m.get("low_1"),m.get("low_01"),m.get("gpu_ms"),m.get("peak_adapter_mib"),m.get("evictions"),m.get("failed_draws"),h.get("accepted"),h.get("reason")])
        return obj
    def record(self,entry):
        entry["time"]=now(); entry["score"]=score(entry.get("metrics")) if entry.get("metrics") else -1e18
        self.history.append(entry)
        with open(STATE/"history.jsonl","a",encoding="utf-8") as f:f.write(json.dumps(entry)+"\n")
        self.checkpoint(entry.get("phase","unknown"),{"last_candidate":entry.get("candidate")})
        return entry
    def prevent_sleep(self):
        # ES_CONTINUOUS|ES_SYSTEM_REQUIRED|ES_DISPLAY_REQUIRED for this process.
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000|0x00000001|0x00000002)
        log("Sleep prevention enabled for campaign process")
    def restore_sleep(self):
        ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        log("Sleep prevention restored")
    def temp_gate(self):
        t=self.nv.read(); log(f"GTX 570 temp {t} C")
        if t is not None and t>=95: raise RuntimeError(f"THERMAL HALT GTX 570 {t}C >=95")
        if t is not None and t>=MAX_TEMP_C: raise RuntimeError(f"thermal abort GTX 570 {t}C >=90")
        if t is not None and t>=85: log(f"THERMAL HOLD warning {t}C >=85")
        return t
    def verify_adapter_before_benchmark(self):
        h=hardware()
        if not h["gtx570_present"]: raise RuntimeError("GTX 570 not present")
        if h["mem_reduct_running"]: raise RuntimeError("Mem Reduct is running")
        self.temp_gate(); return h
    def install_dlls(self,src_dir):
        src=Path(src_dir)
        for n in ("rexruntime.dll","rexgpu-xenos.dll"):
            s=src/n
            if not s.exists(): raise RuntimeError(f"missing built {s}")
            # Preserve working binaries in campaign backup once.
            backup=STATE/"original-binaries"/n
            if not backup.exists():
                backup.parent.mkdir(parents=True,exist_ok=True); shutil.copy2(GAME/n,backup)
            shutil.copy2(s,GAME/n)
        log(f"Installed DLLs from {src}")
    def restore_dlls(self):
        for n in ("rexruntime.dll","rexgpu-xenos.dll"):
            b=STATE/"original-binaries"/n
            if b.exists(): shutil.copy2(b,GAME/n)
        log("Restored original working DLLs")
    def build_runtime(self,label):
        if self.remaining()<120: raise RuntimeError("insufficient time to build")
        env=os.environ.copy()
        env["PATH"]=r"C:\Program Files\LLVM\bin;C:\Program Files\CMake\bin;C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\Common7\IDE\CommonExtensions\Microsoft\CMake\Ninja;"+env["PATH"]
        logfile=STATE/f"build-{label}.log"
        with open(logfile,"w",encoding="utf-8") as out:
            p=subprocess.run(["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(SKATE/"scripts"/"Build-Skate2GpuRuntime.ps1"),"-Jobs","4"],
                             cwd=SKATE,env=env,stdout=out,stderr=subprocess.STDOUT,timeout=min(3600,max(60,self.remaining())))
        if p.returncode: raise RuntimeError(f"runtime build failed {p.returncode}, see {logfile}")
        outdir=SKATE/"tools"/"rexglue-sdk-source"/"out"/"win-amd64"/"Release"
        for n in ("rexruntime.dll","rexgpu-xenos.dll","gpu_backend_test.exe"):
            if not (outdir/n).exists(): raise RuntimeError(f"build missing {n}")
        return outdir
    def correctness(self,outdir,opts,label):
        # Synthetic EDRAM image equality on GTX 570 via existing search script, one candidate.
        report=STATE/"correctness"/label
        report.mkdir(parents=True,exist_ok=True)
        cmd=["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-File",str(SKATE/"scripts"/"Search-Skate2Optimizations.ps1"),
             "-BinaryDirectory",str(outdir),"-ReportDirectory",str(report),"-AdapterName","GTX 570",
             "-HardwareProfile","gf110","-Frames","60","-Repeat","1","-Candidates","none",opts]
        # PowerShell array binding through native argv is unreliable; use -Command with quoted list.
        ps="& '"+str(SKATE/"scripts"/"Search-Skate2Optimizations.ps1")+"' -BinaryDirectory '"+str(outdir)+"' -ReportDirectory '"+str(report)+"' -AdapterName 'GTX 570' -HardwareProfile gf110 -Frames 60 -Repeat 1 -Candidates @('none','"+opts+"')"
        p=run(["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-Command",ps],timeout=min(900,max(60,self.remaining())))
        return p.returncode==0, str(report/"optimizations.json")
    def launch_game(self,opts,seconds,label,warmup_route=True):
        """Launch installed game, drive MnK route, collect telemetry, close."""
        self.verify_adapter_before_benchmark()
        before=set((GAME/"logs"/"performance").glob("gpu-*.json"))
        # Use Launch script in a child PowerShell; it waits for game. KeyboardTest enables MnK.
        ps=(f"& '{GAME}\\scripts\\Launch-Skate2.ps1' -Backend d3d11 -AdapterName 'GTX 570' "
            f"-RenderScale 1 -HardwareProfile gf110 -FrameRate unlimited -FeatureLevel profile "
            f"-Optimizations '{opts}' -Telemetry -KeyboardTest -Windowed")
        proc=subprocess.Popen(["powershell.exe","-NoProfile","-ExecutionPolicy","Bypass","-Command",ps],
                              cwd=GAME,stdout=open(STATE/f"launch-{label}.log","w"),stderr=subprocess.STDOUT)
        game_pid=None; start=time.time()
        try:
            # Wait for skate2.exe
            while time.time()-start<90:
                p=subprocess.run(["powershell","-NoProfile","-Command","(Get-Process skate2 -ErrorAction SilentlyContinue|Select-Object -First 1).Id"],
                                 text=True,capture_output=True)
                if p.stdout.strip().isdigit(): game_pid=int(p.stdout.strip()); break
                if proc.poll() is not None: break
                time.sleep(1)
            if not game_pid: raise RuntimeError("skate2.exe did not start")
            log(f"Game PID {game_pid} opts={opts}")
            route_info=self.drive_route(game_pid,seconds,label)
        except GameDied as e:
            # Preserve crash evidence, reject partial telemetry as gameplay.
            dest=STATE/"telemetry"/label; dest.mkdir(parents=True,exist_ok=True)
            time.sleep(3)
            after=set((GAME/"logs"/"performance").glob("gpu-*.json"))-before
            if after:
                newest=max(after,key=lambda p:p.stat().st_mtime)
                shutil.copy2(newest,dest/"telemetry-partial-invalid.json")
            logs=sorted((GAME/"logs").glob("skate2_*.log"),key=lambda p:p.stat().st_mtime)
            if logs: shutil.copy2(logs[-1],dest/"game.log")
            # Launcher log carries exit code once PowerShell wrapper exits.
            raise
        finally:
            self.close_game(game_pid,proc)
        time.sleep(3)
        after=set((GAME/"logs"/"performance").glob("gpu-*.json"))-before
        if not after: raise RuntimeError("no telemetry JSON produced")
        newest=max(after,key=lambda p:p.stat().st_mtime)
        metrics=parse_telemetry(newest)
        # Copy raw telemetry into campaign evidence.
        dest=STATE/"telemetry"/label; dest.mkdir(parents=True,exist_ok=True)
        shutil.copy2(newest,dest/"telemetry.json")
        csvp=newest.with_suffix(".csv")
        if csvp.exists(): shutil.copy2(csvp,dest/"telemetry.csv")
        logs=sorted((GAME/"logs").glob("skate2_*.log"),key=lambda p:p.stat().st_mtime)
        if logs: shutil.copy2(logs[-1],dest/"game.log")
        metrics["telemetry_json"]=str(dest/"telemetry.json")
        metrics["route"]=route_info
        # Gameplay-window metrics from CSV replace whole-session summary.
        if csvp.exists() and route_info:
            win=csv_window_metrics(csvp,route_info["gameplay_start_offset_s"])
            if win:
                metrics["session_guest_fps"]=metrics.get("guest_fps")
                metrics.update(win); metrics["window"]="gameplay_csv"
        return metrics
    def drive_route(self,pid,seconds,label="route"):
        # Import Catalyst Desktop for foreground-safe SendInput.
        sys.path.insert(0,str(CATALYST))
        from runtime.windows import Desktop
        d=Desktop(pid)
        # Stub proc-like for acquire: it checks poll()
        class P:
            def poll(self): return None
        force_foreground(pid)
        d.acquire(P(),timeout=60)
        log(f"Foreground acquired bounds={d.bounds()}")
        route_start=time.time()
        def check_alive():
            alive,code=pid_alive(pid)
            if not alive:
                try: d.release()
                except Exception: pass
                raise GameDied(pid,time.time()-route_start,code)
        def sleep_checked(dur):
            end=time.time()+dur
            while time.time()<end:
                check_alive(); time.sleep(min(0.5,end-time.time()))
            check_alive()
        def grab():
            for attempt in range(6):
                try:
                    return d.screenshot([d.bounds()[2],d.bounds()[3]])
                except RuntimeError as e:
                    if "foreground" not in str(e) and "bounds" not in str(e) and "focus" not in str(e): raise
                    log(f"FOREGROUND RECOVER {label} attempt={attempt+1}: {e}")
                    check_alive(); force_foreground(pid); d.hwnd=None; d.acquire(P(),timeout=15); sleep_checked(1)
            raise RuntimeError("foreground recovery failed after 6 attempts")
        def shot(tag):
            try:
                im=grab()
                p=STATE/f"screenshot-{label}-{tag}.png"; im.save(p); log(f"screenshot {p}")
                return str(p)
            except Exception as e:
                log(f"screenshot {tag} unavailable: {e}"); return None
        def key(name,hold=0.18):
            check_alive()
            # Guarded input: only send when game window verified foreground.
            try: d.bounds()
            except RuntimeError:
                force_foreground(pid); d.hwnd=None; d.acquire(P(),timeout=15); d.bounds()
            d.send("key",VK[name],True); sleep_checked(hold); d.send("key",VK[name],False); sleep_checked(0.12)
        def hold(names,dur):
            check_alive()
            try: d.bounds()
            except RuntimeError:
                force_foreground(pid); d.hwnd=None; d.acquire(P(),timeout=15); d.bounds()
            for n in names: d.send("key",VK[n],True)
            end=time.time()+dur
            try:
                while time.time()<end:
                    check_alive(); self.temp_gate(); time.sleep(min(1,end-time.time()))
            finally:
                for n in reversed(names):
                    try: d.send("key",VK[n],False)
                    except Exception: pass
            check_alive()
        # Screen-state machine: transitions only on observed screen.
        transitions=[]; last_state=[None]
        def observe(tag=None):
            check_alive()
            im=grab()
            state,conf=classify_screen(im)
            if state!=last_state[0]:
                last_state[0]=state
                entry={"t":round(time.time()-route_start,1),"state":state,"conf":conf}
                transitions.append(entry)
                log(f"STATE {label} {entry}")
                try: im.save(STATE/f"screenshot-{label}-state-{state}-{int(time.time()-route_start)}s.png")
                except Exception: pass
            return state,conf
        def wait_state(wanted,timeout,action=None,action_states=(),max_actions=5):
            """Poll screen until wanted state; act only in action_states."""
            deadline=time.time()+timeout; actions=0; last_action=0
            while time.time()<deadline:
                state,conf=observe()
                if state in wanted: return state
                if action and state in action_states and actions<max_actions and time.time()-last_action>4:
                    log(f"STATE-ACTION {label} state={state} action={action} try={actions+1}")
                    key(action,0.25); actions+=1; last_action=time.time()
                sleep_checked(2)
            raise RuntimeError(f"state machine stuck: wanted {wanted}, last {last_state[0]}, transitions {transitions}")
        # Intro logos are unknown; Press START may auto-advance to menu.
        state=wait_state(("press_start","menu_continue","menu_other","gameplay"),150)
        if state=="press_start":
            state=wait_state(("menu_continue","menu_other","gameplay","loading"),240,action="return",action_states=("press_start",),max_actions=3)
            if state=="loading":
                state=wait_state(("gameplay","menu_continue","menu_other"),300)
        # Main menu: navigate up to Continue Career only while menu observed.
        menu_tries=0
        while state=="menu_other":
            if menu_tries>=8: raise RuntimeError(f"Continue Career highlight never observed: {transitions}")
            log(f"STATE-ACTION {label} menu_other tap w try={menu_tries+1}")
            key("w",0.12); menu_tries+=1; sleep_checked(1)
            state,_=observe()
            if state not in ("menu_continue","menu_other"):
                state=wait_state(("menu_continue","menu_other","gameplay"),30)
        if state=="menu_continue":
            shot("menu-continue")
            log(f"STATE-ACTION {label} menu_continue confirm space")
            key("space",0.25)
            state=wait_state(("gameplay",),240)
        # Confirm gameplay twice, 3s apart, before benchmark timing starts.
        confirm=0
        while confirm<2:
            state,_=observe()
            if state=="gameplay": confirm+=1
            else:
                confirm=0
                state=wait_state(("gameplay",),120)
            if confirm<2: sleep_checked(3)
        gameplay_start=time.time()
        nav_seconds=gameplay_start-route_start
        shot("gameplay-confirmed")
        log(f"GAMEPLAY CONFIRMED {label} nav={nav_seconds:.1f}s transitions={transitions}")
        # Deterministic skating route, benchmark window starts now.
        cycle=0
        while time.time()-gameplay_start<seconds:
            cycle+=1
            hold(["e","w"],4)
            hold(["e","w","a"],2)
            key("down",0.5); key("up",0.25)
            hold(["w","d"],3)
            hold(["e","s"],2)
            key("space",0.2)
            hold(["w"],3)
            if cycle==1: shot("gameplay")
            # Periodic state check: if a menu/pause appears, stop skating keys
            # and recover via Back, bounded.
            if cycle%4==0:
                state,_=observe()
                if state in ("menu_continue","menu_other","press_start"):
                    log(f"STATE-RECOVER {label} unexpected {state} during route, pressing backspace")
                    key("backspace",0.25); sleep_checked(2)
                    wait_state(("gameplay",),60)
        check_alive()
        shot("route-end")
        d.release()
        log(f"Route complete alive pid={pid} nav={nav_seconds:.1f}s gameplay={time.time()-gameplay_start:.1f}s")
        return {"nav_seconds":nav_seconds,"transitions":transitions,
                "gameplay_start_offset_s":nav_seconds}
    def close_game(self,pid,proc):
        alive,_=pid_alive(pid) if pid else (False,None)
        if pid and alive:
            subprocess.run(["powershell","-NoProfile","-Command",f"Stop-Process -Id {pid} -Force -ErrorAction SilentlyContinue"],timeout=30)
        # If game died on its own, let launcher wrapper flush its exit-code log.
        try: proc.wait(timeout=20)
        except Exception:
            proc.kill()
    def evaluate(self,candidate,phase,opts,seconds,build_dir=None,source_patch=None):
        label="".join(c if c.isalnum() or c in "-_" else "_" for c in candidate)[:80]
        entry={"candidate":candidate,"phase":phase,"opts":opts,"accepted":False,"reason":"","metrics":None}
        try:
            if build_dir:
                ok,report=self.correctness(build_dir,opts,label)
                entry["correctness_report"]=report
                if not ok: entry["reason"]="synthetic correctness rejected"; return self.record(entry)
                self.install_dlls(build_dir)
            metrics=self.launch_game(opts,seconds,label)
            entry["metrics"]=metrics
            # Gates
            if "GTX 570" not in (metrics.get("adapter") or ""): entry["reason"]="wrong adapter"
            elif metrics.get("feature_level")!="11_0": entry["reason"]="wrong feature level"
            elif metrics.get("fsr")!="off": entry["reason"]="FSR not off"
            elif metrics.get("input_width")!=1280 or metrics.get("input_height")!=720: entry["reason"]="not 1280x720 guest"
            elif (metrics.get("failed_draws") or 0)!=0: entry["reason"]="failed draws"
            elif (metrics.get("frames") or 0)<300: entry["reason"]="too few guest frames, route may not reach gameplay"
            elif (metrics.get("duration_s") or 0)<seconds*0.7: entry["reason"]=f"partial telemetry duration {metrics.get('duration_s')}s < 70% of {seconds}s route, invalid"
            elif (metrics.get("peak_adapter_mib") or 9999)>1000: entry["reason"]="peak adapter memory too high"
            else:
                entry["accepted"]=True; entry["reason"]="passed gates"
                if not self.best or score(metrics)>self.best.get("score",-1e18):
                    self.best={"candidate":candidate,"opts":opts,"score":score(metrics),"metrics":metrics,"source_patch":source_patch}
                    log(f"NEW BEST {candidate} score={score(metrics):.2f} guest={metrics.get('guest_fps')} low1={metrics.get('low_1')}")
            if entry["accepted"]: self.consecutive_failures=0
            else: self.consecutive_failures+=1
            entry["menu_screenshot"]=str(STATE/f"screenshot-{label}-menu-continue.png")
            entry["gameplay_screenshot"]=str(STATE/f"screenshot-{label}-gameplay.png")
            return self.record(entry)
        except GameDied as e:
            self.failures+=1; self.consecutive_failures+=1
            entry["reason"]=f"game died during route after {e.elapsed:.1f}s exit_code={e.exit_code}; partial telemetry rejected"
            entry["game_died"]={"pid":e.pid,"elapsed_s":e.elapsed,"exit_code":e.exit_code}
            # Append launcher exit line if flushed.
            try:
                ll=(STATE/f"launch-{label}.log").read_text(encoding="utf-8",errors="replace").strip().splitlines()
                if ll: entry["launcher_log_tail"]=ll[-1]
            except Exception: pass
            log(f"CANDIDATE FAIL {candidate}: {entry['reason']}")
            return self.record(entry)
        except Exception as e:
            self.failures+=1; self.consecutive_failures+=1; entry["reason"]=f"error: {e}"; log(f"CANDIDATE FAIL {candidate}: {e}")
            return self.record(entry)
        finally:
            # Rollback to original unless this is preserved best and campaign ending;
            # during search always restore known-good between candidates.
            try: self.restore_dlls()
            except Exception as e: log(f"restore failed: {e}")

    def source_candidate(self,name,phase,path,old,new,opts="residency",seconds=600):
        f=SKATE/path; original=f.read_text(encoding="utf-8")
        if old not in original:
            return self.record({"candidate":name,"phase":phase,"opts":opts,"accepted":False,"reason":f"pattern not found in {path}","metrics":None})
        try:
            f.write_text(original.replace(old,new,1),encoding="utf-8")
            diff=subprocess.run(["git","diff","--",path],cwd=SKATE,text=True,capture_output=True).stdout
            (STATE/f"patch-{name}.diff").write_text(diff,encoding="utf-8")
            outdir=self.build_runtime(name)
            return self.evaluate(name,phase,opts,seconds,build_dir=outdir,source_patch=str(STATE/f"patch-{name}.diff"))
        except Exception as e:
            self.failures+=1
            return self.record({"candidate":name,"phase":phase,"opts":opts,"accepted":False,"reason":f"source candidate error: {e}","metrics":None})
        finally:
            f.write_text(original,encoding="utf-8")
            try:self.restore_dlls()
            except Exception:pass
    def pilot(self):
        log("PILOT START")
        h=hardware(); atomic_json(STATE/"hardware.json",h); log(json.dumps(h))
        if not h["gtx570_present"] or h["mem_reduct_running"]: raise RuntimeError("hardware gate failed")
        # Compile baseline runtime (already may be built; script is incremental).
        outdir=self.build_runtime("pilot")
        # Two short candidates prove evaluation + rollback: baseline none and residency.
        # 90s each route within 15-min pilot including build already done.
        a=self.evaluate("pilot-standard-gf110","pilot","none",75,build_dir=outdir)
        b=self.evaluate("pilot-residency","pilot","residency",75,build_dir=outdir)
        ok=bool(a.get("accepted") and b.get("accepted"))
        result={"pilot_pass":ok,"standard":a,"residency":b,"hardware":h,"temp_c":self.nv.read()}
        atomic_json(STATE/"pilot-result.json",result); self.checkpoint("pilot-complete",{"pilot_pass":ok})
        log(f"PILOT {'PASS' if ok else 'FAIL'}")
        return ok
    def validate(self):
        """Short gate before relaunch: residency reaches gameplay; none either
        completes or its known device-hung death is detected and aborted promptly."""
        log("VALIDATE START")
        h=hardware(); atomic_json(STATE/"hardware.json",h)
        if not h["gtx570_present"] or h["mem_reduct_running"]: raise RuntimeError("hardware gate failed")
        outdir=SKATE/"tools"/"rexglue-sdk-source"/"out"/"win-amd64"/"Release"
        if not (outdir/"rexgpu-xenos.dll").exists(): outdir=self.build_runtime("validate")
        t0=time.time(); a=self.evaluate("validate-residency","validate","residency",90,build_dir=outdir); a_wall=time.time()-t0
        t0=time.time(); b=self.evaluate("validate-standard-none","validate","none",120,build_dir=outdir); b_wall=time.time()-t0
        death_ok=bool(b.get("accepted") or (b.get("game_died") and b_wall<360))
        ok=bool(a.get("accepted") and death_ok)
        result={"validate_pass":ok,"residency":a,"residency_wall_s":a_wall,
                "standard_none":b,"standard_none_wall_s":b_wall,"temp_c":self.nv.read()}
        atomic_json(STATE/"validate-result.json",result); self.checkpoint("validate-complete",{"validate_pass":ok})
        log(f"VALIDATE {'PASS' if ok else 'FAIL'} residency_accepted={a.get('accepted')} none_accepted={b.get('accepted')} none_died={bool(b.get('game_died'))} none_wall={b_wall:.0f}s")
        return ok
    def campaign(self):
        self.prevent_sleep()
        status, error = "complete", None
        try:
            phases=[
              ("baseline",0.05,[("standard-gf110","none"),("residency","residency"),("overdrive","overdrive"),("profile","profile"),("all","all")]),
              ("upload",0.20,[("residency-no-staged","residency,-stagedupload"),("residency-no-adaptive","residency,-adaptiveupload"),("overdrive-no-adaptive","overdrive,-adaptiveupload"),("all-readahead","all"),("residency-no-readahead","residency,-readahead")]),
              ("memory",0.20,[("residency-no-budget","residency,-residencybudget"),("residency-no-selective","residency,-selectiveresident"),("residency-no-trim","residency,-trimtargets"),("residency-no-budgetaware","residency,-budgetaware"),("profile-memory","profile")]),
              ("edram",0.20,[("residency-no-resident","residency,-resident"),("overdrive-no-resident","overdrive,-resident"),("residency-no-resolveconstants","residency,-resolveconstants"),("all-no-resolve","all,-resolve"),("all-no-lazy","all,-lazy")]),
              ("cpu",0.15,[("residency-no-transfercache","residency,-transfercache"),("residency-no-queryflush","residency,-queryflush"),("all-no-cbuffers","all,-cbuffers"),("all-no-batching","all,-batching"),("all-no-direct","all,-direct")]),
            ]
            outdir=SKATE/"tools"/"rexglue-sdk-source"/"out"/"win-amd64"/"Release"
            if not (outdir/"rexgpu-xenos.dll").exists(): outdir=self.build_runtime("campaign-baseline")
            total=self.budget
            for phase,frac,cands in phases:
                phase_deadline=min(self.deadline,time.time()+total*frac)
                for name,opts in cands:
                    if time.time()>phase_deadline or self.remaining()<600: break
                    # 3-minute gameplay evaluations, alternating is approximated by phase order.
                    self.evaluate(name,phase,opts,300 if phase=="baseline" else 600,build_dir=outdir)
                    if self.consecutive_failures>=5: raise RuntimeError("repeated instability: 5 consecutive candidate failures")
                self.checkpoint(phase+"-complete")

            # Source-level candidates, each compiled and rolled back.
            if self.remaining()>5400:
                self.source_candidate("src-staging-2mib","upload-source","sdk-overlay/include/rex/graphics/d3d11/shared_memory.h","kStagingBytes = 1u << 20","kStagingBytes = 2u << 20")
            if self.remaining()>5400:
                self.source_candidate("src-staging-512kib","upload-source","sdk-overlay/include/rex/graphics/d3d11/shared_memory.h","kStagingBytes = 1u << 20","kStagingBytes = 512u << 10")
            # Rebuild clean baseline after source rollbacks.
            outdir=self.build_runtime("post-source-baseline")
            # Fill remaining budget with alternating repeats of top accepted candidates.
            repeat_i=0
            while self.remaining()>5400:
                ranked=sorted([h for h in self.history if h.get("accepted")],key=lambda x:(x.get("score") if x.get("score") is not None else -1e18),reverse=True)
                if not ranked: break
                top=ranked[:5]; h=top[repeat_i%len(top)]; repeat_i+=1
                self.evaluate(f"repeat-{repeat_i}-{h['candidate']}","repeat",h["opts"],600,build_dir=outdir)
                if self.consecutive_failures>=8: raise RuntimeError("repeated instability in repeat phase")
            # Combined: best opts plus single-factor toggles already in history; retest best twice.
            if self.best:
                for i in range(2):
                    if self.remaining()<900: break
                    self.evaluate(f"combined-best-repeat-{i+1}","combined",self.best["opts"],240,build_dir=outdir)
            # Endurance: best candidate long run, bounded by remaining minus report reserve.
            if self.best and self.remaining()>1200:
                secs=int(min(3600,self.remaining()-600))
                self.evaluate("endurance-best","endurance",self.best["opts"],secs,build_dir=outdir)
        except BaseException as e:
            status, error = "failed", f"{type(e).__name__}: {e}"
            raise
        finally:
            # Final report on failure as well as success; restore and the
            # outcome checkpoint run even if reporting itself fails.
            try:
                self.final_report(status, error)
            finally:
                try:
                    self.restore_dlls(); self.restore_sleep()
                finally:
                    self.checkpoint(status, {"error": error})
    def final_report(self,status="complete",error=None):
        ranked=sorted([h for h in self.history if h.get("accepted")],key=lambda x:(x.get("score") if x.get("score") is not None else -1e18),reverse=True)
        lines=["# Momentum V2.2 Campaign Report","",f"Generated {now()}","",
               f"Status: {status}","",
               "Physical GTX 570 validation only for in-game entries. Synthetic correctness is separate.",""]
        if error: lines+=["## Error","",str(error),""]
        lines+=[f"Best: {self.best}","","## Leaderboard",""]
        for h in ranked:
            m=h.get("metrics") or {}; peak=m.get('peak_adapter_mib') or 0; score=h.get('score') or 0
            lines.append(f"- {h.get('candidate')} ({h.get('phase')}): guest {m.get('guest_fps')} FPS, 1% {m.get('low_1')}, 0.1% {m.get('low_01')}, GPU {m.get('gpu_ms')} ms, peak {peak:.1f} MiB, evictions {m.get('evictions')}, failed {m.get('failed_draws')}, score {score:.2f}")
        lines+=["","## Rejected / failed",""]
        for h in self.history:
            if not h.get("accepted"): lines.append(f"- {h.get('candidate')}: {h.get('reason')}")
        lines+=["","## Remaining bottlenecks","",
                "See telemetry JSON per candidate under campaign/telemetry. Targets are not claimed unless measured above."]
        (STATE/"FINAL-REPORT.md").write_text("\n".join(lines),encoding="utf-8")
        atomic_json(STATE/"final.json",{"status":status,"error":error,"best":self.best,"ranked":ranked,"history":self.history})

def main():
    ap=argparse.ArgumentParser(); ap.add_argument("--mode",choices=["pilot","campaign","pilot-then-campaign","validate"],required=True)
    ap.add_argument("--seconds",type=int,default=36000); args=ap.parse_args()
    c=Campaign(args.mode,args.seconds); c.checkpoint("start")
    try:
        if args.mode=="validate":
            ok=c.validate()
            c.final_report("complete" if ok else "failed",None if ok else "validate gate failed")
            c.checkpoint("complete" if ok else "failed",{"validate_pass":ok})
            return 0 if ok else 2
        if args.mode in ("pilot","pilot-then-campaign"):
            if not c.pilot():
                log("Pilot failed, campaign not launched")
                c.final_report("failed","pilot failed, campaign not launched")
                c.checkpoint("failed",{"error":"pilot failed"})
                return 2
            if args.mode=="pilot": return 0
            # Reset deadline for full campaign after pilot.
            c.start=time.time(); c.deadline=c.start+args.seconds; c.failures=0
        c.campaign(); return 0
    except Exception as e:
        log(f"CAMPAIGN BLOCKER: {e}")
        # Final report on failure: a blocked campaign still reports what
        # it evaluated, then restores, then checkpoints the real outcome.
        try:c.final_report("blocked",f"{type(e).__name__}: {e}")
        except Exception as report_error: log(f"final report failed: {report_error}")
        try:c.restore_dlls();c.restore_sleep()
        except Exception:pass
        c.checkpoint("blocked",{"blocker":str(e)})
        return 3
if __name__=="__main__": raise SystemExit(main())

