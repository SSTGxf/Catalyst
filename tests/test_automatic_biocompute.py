import copy
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from integration.biocompute_plan import propose
from integration.discovery import discover
from integration.project_import import import_project
from mutation.rules import generate_edits, apply_edits
from mutation.space import ParameterSpace, configure_search
from profiling.gpu.biocompute_tune import parse_tune
from profiling.gpu.objective import evaluate, configure_objective, objective_metric
from catalyst import load_config

SHADER=b"""#version 450
#ifndef TILE_M
#define TILE_M 32
#endif
layout(local_size_x=8,local_size_y=8) in;
shared float sa[TILE_M][17];
shared float sb[16][33];
// Fixture tokens for the recognized bounded layout.
void main() { for(uint j=0u;j<16u;++j) { float x=sa[ly+i*8u][j]+sb[j][lx+24u]; } for(uint i=0u;i<512u;++i){uint q=i%32u;} }
"""
SOURCES={
    "CMakeLists.txt":b"""project(BioComputeRDNA)
find_package(Vulkan REQUIRED COMPONENTS glslc)
add_executable(biocompute_tune src/tune.cpp)
add_dependencies(biocompute_tune tuned_shaders)
# -DTILE_M=${TILE} shaders/gemm_tuned.comp
""",
    "src/tune.cpp":b"""const char* names[]={"baseline","tile16","tile32","tile64"};
compare(e.download(c),ref,.002,.0002,"single_dispatch");
compare(e.download(c),ref,.002,.0002,"tuned_gemm");
// timing_source= measured_repeats= candidate= selected_variant=
""",
    "src/engine.cpp":b"// device= vendor= driver= device_id= timestamp_bits=\n",
    "shaders/gemm_tuned.comp":SHADER,
}
CFG={"expected_device":"AMD Radeon RX 5700 XT","expected_vendor_id":4098,
     "m":256,"n":256,"k":256,"batch":8,"repeats":9}
def log(ms=1.0):
    return f"""device=AMD Radeon RX 5700 XT vendor=4098 driver=55 local_heap_bytes=8589934592
native_fp16_available=1 device_id=29471 api_version=4202496 subgroup_size=64 max_shared_bytes=65536 timestamp_bits=64
shape=256x256x256 precision=fp32 epilogue=plain dispatches_per_sample=8 requested_subgroup=0 measured_repeats=9 timing_source=gpu
candidate=2 median_ms={ms} p10_ms={ms*.99} p90_ms={ms*1.01} submit_median_ms={ms*1.1} effective_GFLOPS=50
selected_variant=2 selected_ms={ms}
PASS
"""

class AutomaticTests(unittest.TestCase):
    def test_padding_requires_domain(self):
        path="shaders/gemm_tuned.comp"
        edits=list(generate_edits(path,SHADER,["glsl_lds_padding"]))
        self.assertEqual(len(edits),6)
        manifest={"rules":["glsl_lds_padding"],"max_candidates":6}
        self.assertFalse(ParameterSpace({path:SHADER},dict(manifest)).groups)
        e=edits[0]
        selected={**manifest,"domains":{f"{path}:{e.line}":[e.rule]}}
        space=ParameterSpace({path:SHADER},selected)
        self.assertEqual(space.upper_bound,1)
        self.assertEqual(apply_edits(SHADER,[e]),SHADER.replace(b"sa[TILE_M][17]",b"sa[TILE_M][16]"))
        self.assertFalse(list(generate_edits(path,SHADER.replace(b"j<16u",b"j<17u"),["glsl_lds_padding"])))

    def test_adapter_detects_supported_layout_only(self):
        cfg,sites=propose(SOURCES)
        self.assertEqual(len(sites),6)
        self.assertEqual(cfg["benchmark"][7],"tile32")
        self.assertEqual(len(cfg["test"]),3)
        self.assertIsNone(propose({**SOURCES,"src/tune.cpp":b"unrelated"}))
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/"config.json"
            p.write_text(json.dumps(cfg))
            self.assertIn("biocompute_tune",load_config(p)["profiling"]["gpu"])

    @unittest.skipUnless(shutil.which("git"),"Git required")
    def test_folder_to_plan_without_source_markers(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)
            source=root/"source"
            for path,data in SOURCES.items():
                p=source/path
                p.parent.mkdir(parents=True,exist_ok=True)
                p.write_bytes(data)
            receipt=import_project(str(source),root/"import")
            result=discover(receipt["repo"])
            self.assertEqual(result["adapter"],"biocompute_tune")
            self.assertEqual(result["baseline"],receipt["baseline"])
            self.assertEqual(len(result["automatic_sites"]),6)
            self.assertEqual(result["blockers"],[])
            manifest=result["proposed_manifest"]
            self.assertEqual(manifest["max_relative_mad"],.05)
            self.assertEqual(manifest["measurement_retries"],1)
            self.assertEqual(manifest["rules"],["glsl_lds_padding"])
            self.assertEqual(ParameterSpace({"shaders/gemm_tuned.comp":SHADER},manifest).upper_bound,6)
            self.assertEqual((source/"shaders/gemm_tuned.comp").read_bytes(),SHADER)

    def test_native_capture_gates(self):
        b=parse_tune(log(),CFG)
        c=parse_tune(log(.8),CFG)
        result=evaluate({"baseline":[b]*5,"candidate":[c]*5},configure_objective({}),"biocompute_tune")
        self.assertEqual(result["decision"],"promising")
        self.assertAlmostEqual(result["time_reduction_percent"],20)
        self.assertEqual(objective_metric(result),"biocompute_tune_gpu_median")
        for text in (log().replace("timing_source=gpu","timing_source=submit"),
                     log().replace("PASS","FAIL"),log().replace("candidate=2","candidate=1"),
                     log().replace("AMD Radeon RX 5700 XT","Other GPU"),
                     log().replace("shape=256x256x256","shape=128x256x256")):
            with self.assertRaises(ValueError): parse_tune(text,CFG)
        bad=copy.deepcopy(c)
        bad["device"]["driver_version"]=99
        with self.assertRaises(ValueError): evaluate({"baseline":[b]*5,"candidate":[bad]*5},configure_objective({}),"biocompute_tune")

    def test_retry_bounds(self):
        for n in (-1,3,True):
            with self.assertRaises(ValueError): configure_search({"measurement_retries":n})
