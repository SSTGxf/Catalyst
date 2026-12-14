"""Conservative project adapter for the native BioCompute fixed-variant tuner."""
import os
import re

def propose(scanned,device="AMD Radeon RX 5700 XT",device_index=0):
    def txt(p): return scanned.get(p,b"").decode("utf-8",errors="replace")
    cmake=txt("CMakeLists.txt")
    tune=txt("src/tune.cpp")
    engine=txt("src/engine.cpp")
    shader=txt("shaders/gemm_tuned.comp")
    # Require evidence of the actual build, variant and numerical checks.
    if not all(s in cmake for s in ("BioComputeRDNA","add_executable(biocompute_tune src/tune.cpp)",
             "-DTILE_M=${TILE}","shaders/gemm_tuned.comp","add_dependencies(biocompute_tune")):
        return None
    if not all(s in tune for s in ('"baseline","tile16","tile32","tile64"',
             'compare(e.download(c),ref,.002,.0002,"single_dispatch")',
             'compare(e.download(c),ref,.002,.0002,"tuned_gemm")',
             'timing_source=', 'measured_repeats=', 'candidate=', 'selected_variant=')):
        return None
    if not all(s in engine for s in ('device=', 'vendor=', 'driver=', 'device_id=', 'timestamp_bits=')):
        return None
    from mutation.rules import generate_edits
    edits=list(generate_edits("shaders/gemm_tuned.comp",shader.encode("utf-8"),["glsl_lds_padding"]))
    if not edits: return None
    exe="./catalyst-build/bin/biocompute_tune"+(".exe" if os.name=="nt" else "")
    def invocation(m,n,k,repeats,batch):
        return [exe,"fp32",str(m),str(n),str(k),"catalyst-build",str(device_index),"tile32",
                str(repeats),"plain",str(batch),"0"]
    bench=invocation(256,256,256,9,8)
    cfg={"build":[["cmake","-S",".","-B","catalyst-build","-DCMAKE_BUILD_TYPE=Release",
                   "-DCMAKE_RUNTIME_OUTPUT_DIRECTORY=bin","-DCMAKE_RUNTIME_OUTPUT_DIRECTORY_RELEASE=bin"],
                  ["cmake","--build","catalyst-build","--config","Release","--target","biocompute_tune"]],
         "test":[invocation(1,1,1,3,1),invocation(33,65,31,3,1),invocation(64,96,64,3,2)],
         "benchmark":bench,"samples":5,"warmups":1,"timeout_seconds":300,"min_improvement_percent":5,
         "profiling":{"gpu":{"required":True,"inventory":True,
            "biocompute_tune":{"command":bench,"expected_device":device,"expected_vendor_id":4098,
                               "m":256,"n":256,"k":256,"batch":8,"repeats":9},
            "objective":{"captures":5,"min_improvement_percent":5,"max_relative_mad":.05,
                         "min_win_fraction":.8,"max_regression_percent":5}}}}
    return cfg,[{"path":e.path,"line":e.line,"rule":e.rule,
                 "evidence":"Native tile32 GEMM shared-memory stride; preserve logical tile and dispatch geometry."} for e in edits]
