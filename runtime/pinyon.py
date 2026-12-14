"""Pinyon 0.9.5 managed-install adapter using the upstream native test runner."""
import json
import math
import os
from pathlib import Path
import shutil
import stat
import subprocess
import statistics
import sys
import zipfile
import hashlib
from benchmarking.application import fingerprint
from benchmarking.metrics import compare

VERSION="0.9.5"
BUILD=Path("out/build/win-amd64-release")
ROUTE=Path("config/render-tests/fh1-open-world-performance.fh1test")
RUNNER=Path("tools/run-fh1-render-test.py")  # upstream checkout location; not required in launcher payload
LAUNCHER=Path("tools/launch-preview.ps1")

def bundled_runner():
    return Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parents[1]))/"third_party/pinyon-v0.9.5/run-fh1-render-test.py"
EXE="pinyon_shift.exe"

def read_json(p):
    return Path(p).read_text(encoding="utf-8-sig")

def installation_issues(root):
    root=Path(root).resolve()
    problems=[]
    try:
        release=json.loads(read_json(root/"config/release.json"))
        if not isinstance(release,dict): raise ValueError("Release metadata is not an object")
        if release.get("version")!=VERSION:
            problems.append("Release metadata version "+str(release.get("version"))+"; expected "+VERSION)
        if release.get("repository")!="https://github.com/arcanite24/pinyon-shift":
            problems.append("Unsupported repository in release metadata")
    except (OSError,ValueError,TypeError):
        problems.append("Missing or invalid config/release.json")
    for file in (LAUNCHER,ROUTE,BUILD/EXE,BUILD/"pinyon_shift_build.json",
                 Path(".local/game/base/default.xex")):
        if not (root/file).is_file(): problems.append("Missing "+file.as_posix())
    return problems

def prepared(root):
    return not installation_issues(root)

def candidate_roots(selected=None,local_appdata=None):
    roots=[]
    def add(root):
        roots.extend([root,root/"source"/VERSION])
        source=root/"source"
        try:
            # Launcher directory labels can differ from config/release.json.
            roots.extend(sorted((p for p in source.iterdir() if p.is_dir()),key=lambda p:p.name)[:64])
        except OSError: pass
    if selected:
        p=Path(selected).expanduser().resolve()
        if p.is_file(): p=p.parent
        for root in [p,*list(p.parents)[:5]]: roots.append(root)
        add(p)
        add(p/"data")
        if p.name.casefold()=="source":
            add(p.parent)
    app=local_appdata if local_appdata is not None else os.environ.get("LOCALAPPDATA")
    if app:
        d=Path(app)/"PinyonShift"
        pref=d/"install-root.txt"
        try:
            if pref.stat().st_size<4096:
                choice=Path(pref.read_text(encoding="utf-8-sig").strip())
                if choice.is_absolute(): add(choice)
        except OSError: pass
        add(d)
    return list(dict.fromkeys(p.resolve() for p in roots))

def discover(selected=None,local_appdata=None):
    return [str(p) for p in candidate_roots(selected,local_appdata) if prepared(p)]

def detection_details(selected=None,local_appdata=None):
    rows=[]
    for p in candidate_roots(selected,local_appdata):
        if (p/"config/release.json").is_file() or (p/BUILD/EXE).is_file() or (p/"tools/setup-preview.ps1").is_file():
            issues=installation_issues(p)
            if issues: rows.append(str(p)+":\n  "+"\n  ".join(issues))
    return "\n\n".join(rows[:12])

def resolve_install(launcher,preferred=None,local_appdata=None):
    """Use the selected launcher to locate its built installation, not compile it."""
    selected=Path(launcher).resolve()
    if not selected.is_file() or selected.suffix.lower()!=".exe":
        raise ValueError("Select the Pinyon launcher EXE or built pinyon_shift.exe")
    roots=discover(selected,local_appdata)
    if preferred:
        p=Path(preferred).resolve()
        if str(p) not in roots: raise ValueError("Selected installation is not a detected prepared build")
        return p
    if len(roots)!=1:
        raise ValueError("Select a prepared installation: "+("; ".join(roots) if roots else detection_details(selected,local_appdata) or "No built game found; complete launcher setup"))
    return Path(roots[0])

def stage_matching_source(source,installed,destination=None):
    """Check exact host source identity, then optionally stage it in a private build.

    Never extract arbitrary archive paths, run user scripts, or overwrite the live
    installation. The installed toolchain and non-host build inputs remain fixed.
    """
    source=Path(source).resolve()
    installed=Path(installed).resolve()
    archive=None
    try:
        if source.is_dir():
            def load(name):
                path=source/name
                if not path.resolve().is_relative_to(source) or not path.is_file() or path.is_symlink():
                    raise ValueError("Missing source file: "+name)
                if path.stat().st_size>64*1024*1024: raise ValueError("Source file too large: "+name)
                return path.read_bytes()
        elif source.is_file() and source.suffix.lower()==".zip":
            archive=zipfile.ZipFile(source)
            infos=archive.infolist()
            if len(infos)>100000: raise ValueError("Source ZIP has too many entries")
            matches=[i.filename for i in infos if i.filename=="config/release.json" or i.filename.endswith("/config/release.json")]
            if len(matches)!=1: raise ValueError("ZIP must contain exactly one Pinyon release root")
            prefix=matches[0][:-len("config/release.json")]
            index={}
            for i in infos:
                if i.filename.startswith(prefix):
                    if i.filename in index: raise ValueError("Duplicate ZIP member")
                    index[i.filename]=i
            def load(name):
                item=index.get(prefix+name)
                if item is None or item.is_dir(): raise ValueError("Missing source ZIP member: "+name)
                if item.file_size>64*1024*1024: raise ValueError("Source file too large: "+name)
                return archive.read(item)
        else: raise ValueError("Select a Pinyon source folder or ZIP")
        release=json.loads(load("config/release.json").decode("utf-8-sig"))
        if not isinstance(release,dict) or release.get("version")!=VERSION or release.get("repository")!="https://github.com/arcanite24/pinyon-shift":
            raise ValueError("Source must match Pinyon Shift 0.9.5; use its release ZIP, not a different main revision")
        names=["CMakeLists.txt","CMakePresets.json"]
        for directory in ("src","include","cmake"):
            base=installed/directory
            if not base.is_dir(): raise ValueError("Installed host source missing: "+directory)
            for path in sorted(base.rglob("*")):
                st=check_regular(path)
                if stat.S_ISREG(st.st_mode): names.append(path.relative_to(installed).as_posix())
        if len(names)<3: raise ValueError("No installed host source files")
        digest=hashlib.sha256()
        for name in names:
            data=load(name)
            if hashlib.sha256(data).hexdigest()!=fingerprint(installed/name):
                raise ValueError("Source differs from installed baseline: "+name+"; select matching release source")
            digest.update(name.encode("utf-8")+b"\0"+hashlib.sha256(data).digest())
            if destination is not None:
                target=Path(destination)/name
                if not target.resolve().is_relative_to(Path(destination).resolve()):
                    raise ValueError("Unsafe private source path")
                target.write_bytes(data)
        return {"path":str(source),"matched_host_files":len(names),"host_source_sha256":digest.hexdigest()}
    except zipfile.BadZipFile as exc:
        raise ValueError("Invalid source ZIP") from exc
    finally:
        if archive: archive.close()

def tool_python(root):
    data=json.loads(read_json(root/"config/release-toolchain.json"))["python"]
    p=(root/data["install_path"]/data["executable"]).resolve()
    if not p.is_relative_to(root) or not p.is_file(): raise ValueError("Pinyon portable Python missing; complete launcher setup")
    return p

def metadata(root):
    exe=root/BUILD/EXE
    m=json.loads(read_json(root/BUILD/"pinyon_shift_build.json"))
    if str(m.get("executable_sha256","")).lower()!=fingerprint(exe):
        raise ValueError("Pinyon build manifest does not match installed executable")
    return m

def check_regular(p):
    s=p.lstat()
    if p.is_symlink() or getattr(s,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",1024):
        raise ValueError("Cannot isolate symlink/reparse point: "+str(p))
    if not (stat.S_ISDIR(s.st_mode) or stat.S_ISREG(s.st_mode)):
        raise ValueError("Nonregular input: "+str(p))
    return s

def tree_size(root,skip=()):
    total=0
    check_regular(root)
    for directory,dirs,files in os.walk(root,followlinks=False):
        d=Path(directory)
        dirs[:]=[n for n in dirs if (d/n).relative_to(root).as_posix() not in skip]
        for name in dirs: check_regular(d/name)
        for name in files: total+=check_regular(d/name).st_size
    return total

def private_copy(src,dest,skip=()):
    n=tree_size(src,skip)
    if shutil.disk_usage(dest.parent).free<n+2*1024**3:
        raise RuntimeError("Not enough free disk space for a private Pinyon copy")
    def ignore(directory,names):
        d=Path(directory)
        excluded=[]
        for name in names:
            p=d/name
            if p.relative_to(src).as_posix() in skip: excluded.append(name)
            else: check_regular(p)
        return excluded
    shutil.copytree(src,dest,ignore=ignore)

def environment():
    # Do not allow installed environment overrides to redirect the private
    # render state or candidate compilation into a different installation.
    return {k:v for k,v in os.environ.items() if not k.upper().startswith("PINYON_SHIFT_")}

def command(argv,cwd,log,timeout,extra_env=None):
    print("CAR Pinyon: "+Path(argv[0]).name+" "+str(argv[1]),flush=True)
    with Path(log).open("xb") as out:
        p=subprocess.run([str(a) for a in argv],cwd=cwd,env={**environment(),**(extra_env or {})},
                         stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.STDOUT,timeout=timeout)
    if p.returncode: raise RuntimeError("Pinyon command failed; see "+str(log))

def run_case(root,seed,out,backend,timeout):
    python=tool_python(root)
    runner=bundled_runner()
    if not runner.is_file() or not runner.with_name("summarize-performance.py").is_file():
        raise RuntimeError("Catalyst bundled native runner is missing; use the updated Studio build")
    args=[python,runner,root/ROUTE,"--state-root",seed,"--output",out,
          "--configuration","Release","--hidden","--timeout",str(timeout),
          "--game-argument=--gpu_backend="+backend]
    if backend=="vulkan" and (seed/"cache/shaders/shareable").is_dir():
        args.append("--seed-vulkan-shader-storage")
    command(args,root,out.with_suffix(".log"),timeout+90,extra_env={"CATALYST_PINYON_ROOT":str(root)})
    report=json.loads(read_json(out/"result.json"))
    if report.get("result")!="pass" or report.get("build",{}).get("record_matches_executable") is not True:
        raise RuntimeError("Native runner did not confirm a passing identified build")
    if report["build"]["executable_sha256"].lower()!=fingerprint(root/BUILD/EXE):
        raise RuntimeError("Native runner executed a different build")
    captures=report.get("captures",[])
    expected=[("open-world-start",1800),("open-world-end",2700)]
    for c in captures:
        c["name"]=Path(c.get("file","")).stem
    if len(captures)!=2 or [(c.get("name"),c.get("frame")) for c in captures]!=expected:
        raise RuntimeError("Native route capture identity changed")
    # Require vehicle pose evidence; a title/menu screenshot is not a valid driving workload.
    for c in captures:
        pose=c.get("vehicle_pose",{})
        if not all(type(pose.get(k)) in (int,float) and math.isfinite(pose[k]) for k in ("x","y","z")):
            raise RuntimeError("Open-world vehicle pose not present; choose a suitable saved profile")
    if not isinstance(report.get("config"),dict): raise RuntimeError("Missing native run settings")
    perf=report["performance"]
    frames=perf["frames"]
    values=frames["frame_time_us"]
    cadence=perf["presentation"]["cadence_hz"]
    if any(type(v) not in (int,float) or not math.isfinite(v) or v<=0
           for v in (values["median"],values["p95"],values["p99"],cadence["present"],cadence["source_frame"],cadence["simulation_tick"])):
        raise RuntimeError("Missing or invalid native performance metrics")
    if frames["sample_count"]<120: raise RuntimeError("Insufficient native frame samples")
    return {"output":str(out),"exe_sha256":report["build"]["executable_sha256"].lower(),
            "captures":captures,"config":report["config"],"median_frame_us":values["median"],
            "p95_frame_us":values["p95"],"p99_frame_us":values["p99"],
            "present_hz":cadence["present"],"source_frame_hz":cadence["source_frame"],
            "application_loop_hz":cadence["simulation_tick"],"samples":frames["sample_count"]}

def parity(a,b,case):
    from PIL import Image
    from io import BytesIO
    from validation.comparators import image,digest
    def png(p):
        if p.stat().st_size>64*1024*1024: raise ValueError("Native frame exceeds size limit")
        with Image.open(p) as im:
            if im.format!="PPM" or im.width*im.height>16_000_000: raise ValueError("Invalid native PPM")
            im=im.convert("RGB")
            if all(lo==hi for lo,hi in im.getextrema()): raise ValueError("Uniform native frame")
            f=BytesIO(); im.save(f,format="PNG"); return f.getvalue()
    rows=[]
    for left,right in zip(a["captures"],b["captures"]):
        name=left["name"]
        x,y=png(Path(a["output"])/(name+".ppm")),png(Path(b["output"])/(name+".ppm"))
        r=image(x,y,case)
        distance=math.dist([left["vehicle_pose"][k] for k in ("x","y","z")],
                           [right["vehicle_pose"][k] for k in ("x","y","z")])
        passed=r["passed"] and left["game_mode"]==right["game_mode"] and distance<=1.25
        rows.append({"name":name,"pose_distance":distance,"baseline_sha256":digest(x),
                     "candidate_sha256":digest(y),**r,"passed":passed})
    return {"passed":a["config"]==b["config"] and all(r["passed"] for r in rows),"frames":rows}

def run(config,output):
    if os.name!="nt": raise RuntimeError("Native Pinyon adapter requires Windows")
    if not isinstance(config,dict) or set(config)-{"root","launcher","source","state","backend","optimize","captures","pixel_tolerance","max_changed_fraction","timeout","visual_mode"}:
        raise ValueError("Invalid Pinyon plan")
    root=resolve_install(config["launcher"],config.get("root")) if config.get("launcher") else Path(config["root"]).resolve()
    if not prepared(root): raise ValueError("Select the prepared Pinyon 0.9.5 installation, not the unbuilt source ZIP")
    state=Path(config.get("state",root/".local/preview")).resolve()
    if not (state/"config").is_dir() or not list((state/"user").glob("**/ForzaProfile/ForzaProfile")):
        raise ValueError("Play Pinyon once, reach free roam, save and close it")
    import psutil
    if any((p.info.get("name") or "").casefold()==EXE for p in psutil.process_iter(["name"])):
        raise RuntimeError("Close Pinyon before starting Catalyst")
    backend=config.get("backend","vulkan")
    if backend not in ("vulkan","d3d11"): raise ValueError("Unknown backend")
    optimize=config.get("optimize",False)
    count=config.get("captures",5); timeout=config.get("timeout",240)
    if type(optimize) is not bool or type(count) is not int or not 3<=count<=9 or type(timeout) is not int or not 60<=timeout<=900:
        raise ValueError("Invalid run settings")
    from validation.config import configure
    case=configure([{"name":"native","kind":"image","output":"frame.png","command":["native","{validation_dir}"],
              "pixel_tolerance":config.get("pixel_tolerance",0),"max_changed_fraction":config.get("max_changed_fraction",0)}],lambda _:None)[0]
    visual_mode=config.get("visual_mode","adaptive")
    if visual_mode not in ("adaptive","pixel"): raise ValueError("Invalid visual mode")
    original=metadata(root)
    source_info=None
    if optimize:
        if not config.get("source"): raise ValueError("Select matching Pinyon source folder or ZIP for optimization")
        if not (root/"tools/build-preview.ps1").is_file(): raise ValueError("Installed build script missing; complete Pinyon setup")
        source_info=stage_matching_source(config["source"],root)
    root_out=Path(output).resolve()
    if root_out.is_relative_to(root) or root_out.is_relative_to(state):
        raise ValueError("Keep Catalyst output outside Pinyon installation and live save")
    root_out.mkdir(parents=True,exist_ok=False)
    seed=root_out/"seed"; seed.mkdir()
    for name in ("user","config","cache"):
        if (state/name).is_dir(): private_copy(state/name,seed/name)
    baseline_hash=fingerprint(root/BUILD/EXE)
    route_hash=fingerprint(root/ROUTE)
    result={"mode":"pinyon_native","status":"baseline_only","version":VERSION,"backend":backend,
            "root":str(root),"launcher":config.get("launcher"),"selected_source":source_info,"baseline_build":original,"scenario_sha256":route_hash,"baseline":[],"candidate":[],
            "limitations":["Native scripted route, not arbitrary desktop replay.",
                           "Whole-run native frame metrics include loading; not display FPS.",
                           "Sampled visual and pose agreement does not prove whole-game equivalence.",
                           "Compiler-profile tuning, not arbitrary source rewrites.",
                           "Trusted upstream launcher may update ordinary installation caches; the live profile is not passed to it."]}
    candidate_hash=None
    def trial(p,label,index):
        print(f"Pinyon: {label} run {index}/{count}",flush=True)
        if fingerprint(p/ROUTE)!=route_hash: raise RuntimeError("Native scenario changed")
        if fingerprint(root/BUILD/EXE)!=baseline_hash: raise RuntimeError("Original executable changed")
        expected_hash=baseline_hash if p==root else candidate_hash
        if fingerprint(p/BUILD/EXE)!=expected_hash: raise RuntimeError("Trial executable changed")
        row=run_case(p,seed,root_out/f"{label}-{index:02}",backend,timeout)
        if row["exe_sha256"]!=expected_hash: raise RuntimeError("Trial executable identity mismatch")
        return row
    for i in range(count): result["baseline"].append(trial(root,"baseline",i+1))
    ref=result["baseline"][0]
    result["baseline_summary"]={k:statistics.median(r[k] for r in result["baseline"]) for k in ("median_frame_us","p95_frame_us","p99_frame_us","present_hz","source_frame_hz","application_loop_hz")}
    result["visual_mode"]=visual_mode
    if visual_mode=="adaptive":
        from validation.render_variance import calibrate,against_references
        calibration=calibrate(result["baseline"])
        result["visual_calibration"]=calibration
        result["baseline_parity"]=calibration["pairs"]
        passed=calibration["passed"]
        def visual_check(row):
            return against_references(result["baseline"],row,calibration)
    else:
        result["baseline_parity"]=[parity(ref,r,case) for r in result["baseline"][1:]]
        passed=all(r["passed"] for r in result["baseline_parity"])
        def visual_check(row): return parity(ref,row,case)
    if not passed:
        result["status"]="baseline_not_repeatable"
        return result
    print("Pinyon: baseline visual gate passed ("+visual_mode+")",flush=True)
    if not optimize: return result
    # Keep the installed release untouched by compilation. No hard links or
    # copied CMake build caches; use its already provisioned source/toolchain.
    if (root/".git").exists() or not (root/".pinyon-source-sha256").is_file():
        raise ValueError("Automatic private rebuild currently requires the launcher-managed release source")
    candidate=root_out/"candidate-source"
    if shutil.disk_usage(root_out).free<tree_size(root,("out",".local/preview",".local/render-seeds",".local/native-renderer"))+20*1024**3:
        raise RuntimeError("Insufficient disk space for private source copy and rebuild (20 GiB build reserve)")
    print("Pinyon: preparing private candidate source",flush=True)
    private_copy(root,candidate,("out",".local/preview",".local/render-seeds",".local/native-renderer"))
    staged=stage_matching_source(config["source"],root,candidate)
    if staged!=source_info: raise RuntimeError("Selected source changed during the experiment")
    old=original.get("cpu_baseline")
    profile="sse4.1" if old=="fma" else "auto"
    ps=Path(os.environ.get("SystemRoot","C:/Windows"))/"System32/WindowsPowerShell/v1.0/powershell.exe"
    print("Pinyon: compiling candidate ("+profile+"); detailed output in build.log",flush=True)
    command([ps,"-NoProfile","-ExecutionPolicy","Bypass","-File",candidate/"tools/build-preview.ps1",
             "-CpuBaseline",profile],candidate,root_out/"build.log",7200)
    print("Pinyon: candidate compilation finished; verifying build",flush=True)
    new=metadata(candidate)
    candidate_hash=fingerprint(candidate/BUILD/EXE)
    result["candidate_build"]=new
    if new.get("cpu_baseline")==old or fingerprint(candidate/BUILD/EXE)==baseline_hash:
        result["status"]="no_distinct_candidate"
        return result
    # Interleave fresh original/candidate runs after compilation; require
    # two independent timing phases and parity on every captured candidate.
    for phase in (1,2):
        b=[]; c=[]
        for i in range(count):
            for p,label,rows in ((root,"baseline",b),(candidate,"candidate",c)) if i%2==0 else ((candidate,"candidate",c),(root,"baseline",b)):
                rows.append(trial(p,f"phase{phase}-{label}",i+1))
        print(f"Pinyon: phase {phase} visual and timing evaluation",flush=True)
        visual=[visual_check(r) for r in b+c]
        primary=compare([r["p99_frame_us"] for r in b],[r["p99_frame_us"] for r in c],False)
        regressions={k:statistics.median(r[k] for r in c)/statistics.median(r[k] for r in b)-1
                     for k in ("median_frame_us","p95_frame_us")}
        cadence_ok=all(statistics.median(r[k] for r in c)>=.95*statistics.median(r[k] for r in b)
                       for k in ("source_frame_hz","application_loop_hz"))
        row={"baseline":b,"candidate":c,"visual":visual,"timing":primary,"secondary_regressions":regressions,
             "passed":all(v["passed"] for v in visual) and primary["promising"] and max(regressions.values())<=.05 and cadence_ok}
        result.setdefault("phases",[]).append(row)
        if not row["passed"]:
            result["status"]="candidate_rejected"
            return result
    result["status"]="reviewable_compiler_profile"
    result["candidate_executable"]=str(candidate/BUILD/EXE)
    return result
