import tempfile
import unittest
from pathlib import Path
from analysis.atlas_shader import source_inventory,spirv

class ShaderTests(unittest.TestCase):
    def test_source(self):
        rows=source_inventory("// [numthreads(8,8,1)]\nRWTexture2D<float4> Output : register(u0, space1);\n[numthreads(16,4,1)]\ngroupshared float tile[64];\nGroupMemoryBarrierWithGroupSync();\n")
        self.assertEqual([r["kind"] for r in rows],["register_binding","local_size","shared_storage","barrier_candidate"])
        self.assertEqual(rows[0]["space"],1)
        self.assertEqual(rows[1]["size"],[16,4,1])
    def test_spirv(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"shader.txt"
            p.write_text('OpEntryPoint GLCompute %main "main" %buf\nOpExecutionMode %main LocalSize 8 8 1\nOpDecorate %buf Binding 0\n%buf = OpVariable %ptr StorageBuffer\n%main = OpFunction %void None %type\n%entry = OpLabel\nOpControlBarrier %scope %scope %sem\nOpBranch %exit\n%exit = OpLabel\nOpReturn\nOpFunctionEnd\n')
            g=spirv(p)
            self.assertEqual(g["variables"]["%buf"]["decorations"][0]["kind"],"Binding")
            self.assertEqual(g["events"][0]["opcode"],"OpControlBarrier")
            self.assertEqual(g["edges"][0]["to"],"%exit")
