import tempfile
from pathlib import Path
from unittest.mock import patch
import unittest
from PIL import Image
from runtime.plan import save
from runtime.compare import comparison

class RuntimeComparisonTests(unittest.TestCase):
    def fixture(self,root):
        base=root/"base.exe"; base.write_bytes(b"baseline")
        cand=root/"candidate.exe"; cand.write_bytes(b"candidate")
        plan=root/"plan.json"
        save(plan,{"schema_version":1,"seconds":5,"warmup_seconds":1,"startup_seconds":1,
                   "size":[64,64],"events":[],"checkpoints":[2,3,4]})
        return {"baseline":str(base),"candidate":str(cand),"plan":str(plan),
                "presentmon":str(root/"pm.exe"),"captures":3}
    def fake_replay(self,exe,args,plan,*,frames=None,csv=None,presentmon=None):
        self.calls.append((exe.name,frames is not None))
        if frames is not None:
            frames.mkdir()
            for i in range(1,4):
                im=Image.new("RGB",(64,64),(1,2,3))
                im.putpixel((0,0),(10,10,10))
                if self.bad and exe.name=="candidate.exe" and i==2:
                    im.putpixel((2,2),(255,0,0))
                im.save(frames/f"frame_{i:03}.png")
        else:
            interval=20 if exe.name=="base.exe" else 10
            lines=["Application,ProcessID,SwapChainAddress,Runtime,TimeInSeconds,MsBetweenPresents,Dropped"]
            for i in range(4000//interval+1):
                lines.append(f"{exe.name},42,0x1,DXGI,{i*interval/1000:.6f},{interval},0")
            csv.write_text("\n".join(lines)+"\n",encoding="utf-8")
    def test_paired_timing_and_visual_confirmation(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); self.calls=[]; self.bad=False
            with patch("runtime.compare.replay",side_effect=self.fake_replay):
                r=comparison(self.fixture(root),root/"out")
            self.assertEqual(r["status"],"measured")
            self.assertEqual(r["summary"]["baseline"]["average_present_fps"],50)
            self.assertEqual(r["summary"]["candidate"]["average_present_fps"],100)
            self.assertTrue(r["visual_confirmation"]["passed"])
            self.assertEqual([n for n,visual in self.calls if not visual],
                             ["base.exe","candidate.exe","candidate.exe","base.exe","base.exe","candidate.exe"])
    def test_visual_failure_blocks_timing(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td); self.calls=[]; self.bad=True
            with patch("runtime.compare.replay",side_effect=self.fake_replay):
                r=comparison(self.fixture(root),root/"out")
            self.assertEqual(r["status"],"visual_regression")
            self.assertTrue(all(visual for _,visual in self.calls))
            self.assertFalse(r["visual_parity"]["frames"][1]["passed"])
