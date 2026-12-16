"""Discover integration candidates from a pinned Git tree, without running project code."""
import ast
from collections import Counter
import json
from pathlib import Path, PurePosixPath
import re
import shutil
import subprocess
import tempfile

from git_tools import find_git
from mutation.rules import RULES,generate_edits,CPP

MAX_TREE_BYTES=16*1024*1024
MAX_SCAN_BYTES=24*1024*1024
MAX_FILES=4000
MAX_FILE_BYTES=512*1024
SHADERS={".comp",".glsl",".vert",".frag",".hlsl",".hlsli"}
LANGUAGES={**{s:"C/C++" for s in CPP},**{s:"shader" for s in SHADERS},
           ".py":"Python",".rs":"Rust",".cs":"C#",".js":"JavaScript",".ts":"TypeScript",".cu":"CUDA"}
SKIP={"vendor","third_party","third-party","node_modules","external","deps","build","dist","target",".git",".venv","gpu-build"}

def read_git(repo,*args,limit=MAX_TREE_BYTES):
    with tempfile.TemporaryFile() as out:
        p=subprocess.run([find_git(),"-C",str(repo),*args],stdin=subprocess.DEVNULL,
                         stdout=out,stderr=subprocess.PIPE,timeout=60)
        if p.returncode:
            raise RuntimeError(p.stderr.decode(errors="replace")[-2048:])
        if out.tell()>limit:
            raise ValueError("Git discovery output exceeds bounded limit")
        out.seek(0)
        return out.read()

def tree(repo,ref):
    sha=read_git(repo,"rev-parse","--verify","--end-of-options",ref+"^{commit}",limit=128).decode().strip()
    raw=read_git(repo,"ls-tree","--full-tree","-r","-l","-z",sha)
    result={}
    ignored=0
    for item in raw.split(b"\0"):
        if not item:
            continue
        meta,path=item.split(b"\t",1)
        mode,kind,oid,size=meta.decode("ascii").split()
        try:
            path=path.decode("utf-8")
        except UnicodeDecodeError:
            ignored+=1
            continue
        parts=PurePosixPath(path).parts
        if (mode not in ("100644","100755") or kind!="blob" or
            any(x.lower() in SKIP for x in parts[:-1]) or "\\" in path or ":" in path):
            ignored+=1
            continue
        result[path]=(oid,int(size))
    return sha,result,ignored

def command_item(command,evidence,kind):
    return {"command":command,"evidence":evidence,"kind":kind,"review_required":True}

def hints(path,source):
    result=[]
    suffix=PurePosixPath(path).suffix.lower()
    try:
        text=source.decode("utf-8")
    except UnicodeDecodeError:
        return result
    if suffix==".py":
        try:
            root=ast.parse(text)
        except (SyntaxError,ValueError,RecursionError):
            return result
        for node in ast.walk(root):
            if isinstance(node,ast.Return) and isinstance(node.value,ast.Call):
                v=node.value
                if isinstance(v.func,ast.Name) and v.func.id=="sum" and len(v.args)==1 and not v.keywords:
                    arg=v.args[0]
                    if isinstance(arg,ast.Call) and isinstance(arg.func,ast.Name) and arg.func.id=="range" and len(arg.args)==1 and isinstance(arg.args[0],ast.Name) and not arg.keywords:
                        result.append({"path":path,"line":node.lineno,"kind":"range_sum","risk":"semantic",
                                       "note":"Review built-in binding, input contract and correctness before adding an opt-in marker."})
    elif suffix in CPP|SHADERS:
        for i,line in enumerate(text.splitlines(),1):
            if re.match(r"\s*#\s*define\s+\w*(?:TILE|BLOCK|GROUP|THREAD|BATCH|UNROLL|WORKER)\w*\s+[0-9]+\s*$",line,re.I):
                result.append({"path":path,"line":i,"kind":"numeric_tuning_macro","risk":"resource_or_semantic",
                               "note":"Review host/shader geometry, resource limits and correctness before marking alternatives."})
            elif suffix in CPP and re.match(r"\s*for\s*\(",line):
                result.append({"path":path,"line":i,"kind":"loop","risk":"compiler_or_semantic",
                               "note":"Profile first; loop shape alone is not evidence of a bottleneck."})
            if len(result)>=40:
                break
    return result[:40]

def discover(repo,baseline="HEAD",benchmark=None,build_system=None,compiler_cache=False,profile=None,experiment_config=None,gpu_device=None,gpu_index=0,autonomous=False):
    repo=Path(repo).expanduser().resolve()
    if not repo.is_dir():
        raise ValueError("Discovery requires a local Git repository")
    repo=Path(read_git(repo,"rev-parse","--show-toplevel",limit=8192).decode("utf-8").strip())
    sha,entries,ignored=tree(repo,baseline)
    paths=sorted(entries)
    languages=Counter(LANGUAGES[PurePosixPath(p).suffix.lower()] for p in paths if PurePosixPath(p).suffix.lower() in LANGUAGES)
    # Build descriptors and manifests first; then source files. All reads use the pinned tree.
    descriptors={"CMakeLists.txt","Makefile","makefile","GNUmakefile","Cargo.toml","pyproject.toml","setup.py",
                 "pytest.ini","setup.cfg","requirements.txt","vcpkg.json","conanfile.txt","conanfile.py","package.json"}
    def priority(p):
        x=PurePosixPath(p)
        return (0 if x.name in descriptors or x.suffix in (".sln",".csproj",".vcxproj") or p in (".catalyst/experiment.json",".catalyst/mutations.json") else 1,p)
    selected=sorted((p for p in paths if PurePosixPath(p).name in descriptors or PurePosixPath(p).suffix.lower() in LANGUAGES or
                     PurePosixPath(p).suffix in (".sln",".csproj",".vcxproj") or p in (".catalyst/experiment.json",".catalyst/mutations.json")),key=priority)
    scanned={}
    nbytes=0
    truncated=False
    for path in selected:
        oid,size=entries[path]
        if size>MAX_FILE_BYTES:
            truncated=True
            continue
        if len(scanned)>=MAX_FILES or nbytes+size>MAX_SCAN_BYTES:
            truncated=True
            break
        scanned[path]=read_git(repo,"cat-file","blob",oid,limit=MAX_FILE_BYTES)
        nbytes+=size
    def txt(p):
        return scanned.get(p,b"").decode("utf-8",errors="replace")
    systems=[]
    builds={}
    tests={}
    benchmarks=[]
    dependencies=[]
    def add_system(name,evidence,commands):
        systems.append({"name":name,"evidence":evidence})
        builds[name]=commands
    cache=None
    if "CMakeLists.txt" in entries:
        configure=["cmake","-S",".","-B","catalyst-build","-DCMAKE_BUILD_TYPE=Release"]
        if compiler_cache:
            cache=shutil.which("ccache")
            if cache:
                configure.extend(["-DCMAKE_C_COMPILER_LAUNCHER="+cache,"-DCMAKE_CXX_COMPILER_LAUNCHER="+cache])
        add_system("cmake",["CMakeLists.txt"],[configure,["cmake","--build","catalyst-build","--config","Release"]])
        cmakes=[p for p in scanned if PurePosixPath(p).name=="CMakeLists.txt"]
        test_files=[p for p in cmakes if re.search(r"\b(?:add_test|gtest_discover_tests|catch_discover_tests)\s*\(",txt(p),re.I)]
        if test_files:
            tests["cmake"]=command_item(["ctest","--test-dir","catalyst-build","-C","Release","--output-on-failure","--no-tests=error"],test_files[:30],"ctest")
        for p in cmakes:
            for name in re.findall(r"\bfind_package\s*\(\s*([A-Za-z0-9_+-]+)",txt(p),re.I):
                dependencies.append({"name":name,"evidence":p,"kind":"cmake_package"})
            for name in re.findall(r"\badd_executable\s*\(\s*([A-Za-z0-9_.+-]+)",txt(p),re.I):
                if re.search(r"bench|perf|bandwidth|endurance|tune",name,re.I):
                    benchmarks.append({"kind":"cmake_target","target":name,"evidence":p,"command":None,
                                       "note":"Resolve executable path, arguments and scene after build."})
    if "Cargo.toml" in entries:
        add_system("cargo",["Cargo.toml"],[["cargo","build","--release"]])
        rust_tests=[p for p in scanned if p.endswith(".rs") and (p.startswith("tests/") or re.search(r"#\s*\[\s*test\s*\]",txt(p)))]
        if rust_tests:
            tests["cargo"]=command_item(["cargo","test","--release"],rust_tests[:30],"cargo_test")
        if any(p.startswith("benches/") for p in paths):
            benchmarks.append({"kind":"cargo_bench","evidence":"benches/","command":None,"note":"Select a deterministic bench executable; cargo bench includes harness/build overhead."})
        dependencies.append({"name":"Cargo.toml","evidence":"Cargo.toml","kind":"rust_manifest"})
    pyfiles=[p for p in scanned if p.endswith(".py")]
    if pyfiles:
        add_system("python",[p for p in ("pyproject.toml","setup.py") if p in entries] or pyfiles[:3],[])
        pytest=bool("pytest.ini" in entries or re.search(r"\[tool\.pytest\.ini_options\]",txt("pyproject.toml")) or
                    any(re.search(r"^\s*(?:import pytest\b|from pytest\b)",txt(p),re.M) for p in pyfiles if PurePosixPath(p).name.startswith("test_")))
        pytests=[p for p in pyfiles if PurePosixPath(p).name.startswith("test_") and
                 re.search(r"\b(?:def test_|unittest\.TestCase)",txt(p))]
        if pytests:
            cmd=["{python}","-m","pytest","-q"] if pytest else ["{python}","-m","unittest","discover","-s","tests" if any(p.startswith("tests/") for p in pytests) else ".", "-v"]
            tests["python"]=command_item(cmd,pytests[:30],"pytest" if pytest else "unittest")
        for p in pyfiles:
            if re.fullmatch(r"(?:benchmark|bench|perf)(?:_[A-Za-z0-9_]+)?\.py",PurePosixPath(p).name,re.I) and re.search(r"""__name__\s*==\s*['"]__main__['"]""",txt(p)):
                benchmarks.append(command_item(["{python}",p],[p],"python_script"))
        for p in paths:
            if PurePosixPath(p).name.startswith("requirements") and p.endswith(".txt") or p=="pyproject.toml":
                dependencies.append({"name":p,"evidence":p,"kind":"python_manifest"})
    make=next((p for p in ("Makefile","makefile","GNUmakefile") if p in entries),None)
    if make:
        add_system("make",[make],[["make","-f",make]])
        if re.search(r"^test\s*:",txt(make),re.M):
            tests["make"]=command_item(["make","-f",make,"test"],[make],"make_test")
        if re.search(r"^benchmark\s*:",txt(make),re.M):
            benchmarks.append(command_item(["make","-f",make,"benchmark"],[make],"make_target"))
    solutions=[p for p in paths if p.endswith(".sln")]
    if solutions:
        add_system("msbuild",solutions,[["msbuild",solutions[0],"/p:Configuration=Release"]] if len(solutions)==1 else [])
        if len(solutions)==1 and any(p.endswith(".csproj") and "Microsoft.NET.Test.Sdk" in txt(p) for p in scanned):
            tests["msbuild"]=command_item(["dotnet","test",solutions[0],"--configuration","Release"],solutions,"dotnet_test")
    for p in paths:
        if PurePosixPath(p).name in ("vcpkg.json","conanfile.txt","conanfile.py","package.json"):
            dependencies.append({"name":p,"evidence":p,"kind":"dependency_manifest"})
    marked=[]
    potential=[]
    for path,source in scanned.items():
        if PurePosixPath(path).suffix.lower() not in LANGUAGES and PurePosixPath(path).name!="CMakeLists.txt":
            continue
        for edit in generate_edits(path,source,[r for r in RULES if r not in ("glsl_lds_padding","cmake_auto_native","cmake_auto_shader","cpp_auto_unsigned_pow2","cpp_auto_unsigned_mul_pow2") and not r.startswith("python_auto_")]):
            if len(marked)>=1024:
                truncated=True
                break
            marked.append({"path":path,"line":edit.line,"rule":edit.rule})
        if len(potential)<500:
            potential.extend(hints(path,source)[:500-len(potential)])
    if autonomous:
        from .autoconfig import cmake_workloads,choose_build
        benchmarks.extend(cmake_workloads(scanned))
    chosen=build_system
    if chosen and chosen not in builds:
        raise ValueError("Requested build system was not discovered")
    if not chosen and len(systems)==1:
        chosen=systems[0]["name"]
    if autonomous and not chosen: chosen=choose_build(systems,tests,benchmarks)
    blockers=[]
    config=None
    automatic=[]
    if experiment_config is not None:
        if benchmark is not None or build_system is not None or compiler_cache:
            raise ValueError("Explicit experiment configuration excludes generated build/benchmark options")
        if not experiment_config.get("test"):
            blockers.append("Explicit configuration requires correctness tests")
        else:
            config=experiment_config
    elif ".catalyst/experiment.json" in scanned and not benchmark and not build_system:
        try:
            obj=json.loads(txt(".catalyst/experiment.json"))
            from catalyst import load_config
            if not isinstance(obj,dict) or not obj.get("test"):
                raise ValueError("Explicit descriptor requires correctness tests")
            with tempfile.TemporaryDirectory(prefix="catalyst-discovery-") as td:
                descriptor=Path(td)/"experiment.json"
                descriptor.write_text(json.dumps(obj),encoding="utf-8")
                config=load_config(descriptor)
        except (ValueError,TypeError) as exc:
            blockers.append("Invalid explicit descriptor: "+str(exc))
    else:
        if not chosen:
            blockers.append("Select a build system; discovery cannot resolve multiple systems or no known system")
        if chosen and chosen not in tests:
            blockers.append("No supported correctness test command detected; supply a real test suite")
        compatible_benches=[b["command"] for b in benchmarks if b.get("command") and
                            ((chosen=="python" and b["kind"]=="python_script") or (chosen=="make" and b["kind"]=="make_target"))]
        if benchmark is None and len(compatible_benches)==1:
            benchmark=compatible_benches[0]
        if autonomous and benchmark is None and chosen=="cmake":
            candidates=[b for b in benchmarks if b["kind"]=="cmake_ctest_workload"]
            if candidates: benchmark=candidates[0]["command"]
        if benchmark is None:
            blockers.append("Select a representative benchmark command and workload settings")
        else:
            from catalyst import command
            command(benchmark)
        if chosen=="msbuild" and not builds[chosen]:
            blockers.append("Select a specific solution")
        if not blockers and chosen:
            config={"build":builds[chosen],"test":[tests[chosen]["command"]],"benchmark":benchmark,
                    "samples":5,"warmups":1,"timeout_seconds":300,"min_improvement_percent":5}
            if autonomous:
                selected=next((b for b in benchmarks if b["kind"]=="cmake_ctest_workload" and b.get("command")==benchmark),None)
                if selected: config["ctest_workload"]={"name":selected["name"],"target":selected["target"]}
    if compiler_cache and chosen=="cmake" and not cache:
        blockers.append("Verified ccache not installed; no launcher added")
    if config and compiler_cache and chosen=="cmake" and cache:
        config["build_cache"]={"kind":"ccache","launcher":cache,"mode":"strict"}
    gpu=bool(config and config.get("profiling",{}).get("gpu",{}).get("objective"))
    for path,source in scanned.items():
        if len(automatic)+len(marked)>=1024:
            break
        if PurePosixPath(path).suffix.lower()!=".py":
            continue
        for edit in generate_edits(path,source,[r for r in RULES if r.startswith("python_auto_")]):
            if len(automatic)+len(marked)>=1024:
                truncated=True
                break
            automatic.append({"path":path,"line":edit.line,"rule":edit.rule})
    if autonomous and chosen=="cmake" and config:
        # Restrict automatic compiler changes to the executable actually measured when known.
        from mutation.native_auto import targets
        selected_target=next((b["target"] for b in benchmarks if b.get("command")==config["benchmark"] and b["kind"]=="cmake_ctest_workload"),None)
        for path,source in scanned.items():
            if PurePosixPath(path).name!="CMakeLists.txt": continue
            text=source.decode("utf-8",errors="replace")
            allowed={i+1 for i,target,_ in targets(text) if selected_target is None or target==selected_target}
            for edit in generate_edits(path,source,["cmake_auto_native"]):
                if edit.line in allowed and len(automatic)+len(marked)<1024:
                    automatic.append({"path":path,"line":edit.line,"rule":edit.rule})
    if autonomous and config:
        for path,source in scanned.items():
            suffix=PurePosixPath(path).suffix.lower()
            rules=["cpp_auto_unsigned_pow2","cpp_auto_unsigned_mul_pow2"] if suffix in CPP else ["cmake_auto_shader"] if gpu and PurePosixPath(path).name=="CMakeLists.txt" else []
            if not rules: continue
            for edit in generate_edits(path,source,rules):
                if len(automatic)+len(marked)<1024: automatic.append({"path":path,"line":edit.line,"rule":edit.rule})
    approved=[m for m in marked if (gpu or not m["rule"].startswith(("glsl_define_","hlsl_define_"))) and
              (not m["rule"].startswith("cmake_pgo_") or config and config.get("pgo",{}).get("switch_file")==m["path"])]+automatic
    # Never let a file-level rule allowlist implicitly enable unrelated markers.
    files=sorted({m["path"] for m in approved})[:100]
    rules=[r for r in RULES if any(m["rule"].startswith(r+"_") for m in approved)]
    domains={}
    for m in approved:
        if m["path"] in files:
            domains.setdefault(f'{m["path"]}:{m["line"]}',[]).append(m["rule"])
    manifest=None
    if files and config:
        manifest={"files":files,"rules":rules,"domains":domains,"max_changes":2 if len(domains)>1 else 1,
                  "max_candidates":min(12,len(approved) if len(domains)==1 else 12),"strategy":"adaptive",
                  "max_relative_mad":.1,"min_win_fraction":.8,"progressive_depth":True}
        manifest.update(expected_baseline=sha,adaptive_sampling=True,baseline_retries=1,measurement_retries=1,max_relative_mad=.05)
        if "cpp_cache_block" in rules:
            from profiling.cpu_cache import cache_inventory,suggested_target
            target=suggested_target(cache_inventory())
            if target is not None: manifest["cache_target_bytes"]=target
        if autonomous:
            manifest["profile_initial"]=True
            manifest["reprofile_confirmed"]=True
        if len(domains)>1:
            manifest["iterative_refinement"]=True
            manifest["parent_confirmation"]=True
        if profile:
            from .hotspots import map_hotspots
            manifest["site_priorities"]=map_hotspots(profile,sha,[m for m in approved if m["path"] in files],scanned)
    if ".catalyst/mutations.json" in scanned and config:
        try:
            from mutation.search import load_manifest
            from mutation.space import ParameterSpace
            with tempfile.TemporaryDirectory(prefix="catalyst-sdk-") as td:
                descriptor=Path(td)/"mutations.json"
                descriptor.write_bytes(scanned[".catalyst/mutations.json"])
                candidate=load_manifest(descriptor)
            if candidate.get("expected_baseline") not in (None,sha): raise ValueError("Descriptor is pinned to another revision")
            if candidate.get("history"): raise ValueError("Set local history path in Studio, not repository descriptors")
            source_map={p:scanned[p] for p in candidate["files"] if p in scanned}
            if set(source_map)!=set(candidate["files"]): raise ValueError("Descriptor files must be scanned regular source files")
            candidate["expected_baseline"]=sha
            if not ParameterSpace(source_map,candidate).groups: raise ValueError("No eligible declared sites")
            manifest=candidate
        except (ValueError,TypeError,KeyError) as exc:
            manifest=None
            blockers.append("Invalid mutation descriptor: "+str(exc))
    if not manifest and not approved:
        blockers.append("No eligible reviewed mutation rule for this source; static hints alone cannot generate safe candidates")
    required={"cmake":["cmake","ctest"],"python":["python"],"make":["make"],"cargo":["cargo","rustc"],"msbuild":["msbuild"]}.get(chosen,[])
    readiness=[]
    for tool in required:
        path=shutil.which(tool)
        if autonomous:
            try:
                if tool=="python":
                    from profiling.base import python_executable
                    path=python_executable()
                elif tool in ("cmake","ctest"):
                    from toolchain import find_cmake
                    cmake=Path(find_cmake())
                    if tool=="cmake": path=str(cmake)
                    else:
                        sibling=cmake.with_name("ctest"+cmake.suffix)
                        path=str(sibling) if sibling.is_file() else path
            except (OSError,ValueError,RuntimeError): pass
            if not path: blockers.append("Required tool not detected: "+tool+"; configure toolchain in Settings.")
        readiness.append({"tool":tool,"status":"found" if path else "not found","path":path or ""})
    return {"schema_version":1,"baseline":sha,"source":"committed_git_tree","review_required":True,
            "tracked_files":len(entries),"ignored_files":ignored,"scanned_files":len(scanned),"scanned_bytes":nbytes,
            "scan_truncated":truncated,"languages":dict(languages),"build_systems":systems,"selected_build_system":chosen,
            "test_candidates":tests,"benchmark_candidates":benchmarks[:100],"dependencies":dependencies[:300],
            "marked_sites":marked,"automatic_sites":automatic,"adapter":None,"static_suggestions":potential,"blockers":blockers,
            "toolchain_readiness":readiness,
            "proposed_config":config,"proposed_manifest":manifest,
            "limitations":["Discovery does not execute project code, install dependencies, or establish benchmark correctness.",
                           "Review tests, actual build output paths, dependencies, workload arguments and GPU identity before running.",
                           "Only supported automatic rules with explicitly reviewed site domains can transform unmarked source. Static hints are not measured hotspots."]}
