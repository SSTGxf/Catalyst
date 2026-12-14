import unittest
from pathlib import Path
import tempfile
from PIL import Image,ImageDraw
from validation.render_variance import metrics,limits,CAPS,calibrate,against_references

class RenderVarianceTests(unittest.TestCase):
    def frame(self,delta=0):
        im=Image.new("RGB",(96,64),(80+delta,100+delta,120+delta))
        ImageDraw.Draw(im).rectangle((8,8,45,45),fill=(160+delta,120+delta,50+delta))
        return im
    def test_identical_and_small_changes(self):
        m=metrics(self.frame(),self.frame())
        self.assertEqual(m["rgb_mae"],0)
        self.assertAlmostEqual(m["ssim_loss"],0)
        self.assertTrue(limits([metrics(self.frame(),self.frame(1))])["passed"])
    def test_caps_never_relax(self):
        bad=dict(CAPS); bad["rgb_mae"]=11
        c=limits([bad])
        self.assertFalse(c["passed"])
        self.assertEqual(c["limits"]["rgb_mae"],CAPS["rgb_mae"])
    def test_dimensions_rejected(self):
        with self.assertRaises(ValueError): metrics(self.frame(),Image.new("RGB",(8,8)))
    def test_calibrate_then_reject_defect_and_pose(self):
        with tempfile.TemporaryDirectory() as d:
            def run(name,im,pose=0):
                p=Path(d)/name; p.mkdir(); im.save(p/"scene.ppm")
                return {"output":str(p),"exe_sha256":"same","config":{"backend":"vulkan"},
                        "captures":[{"name":"scene","frame":20,"game_mode":17,
                                     "vehicle_pose":{"x":pose,"y":0,"z":0}}]}
            refs=[run(str(i),self.frame(i)) for i in range(3)]
            cal=calibrate(refs)
            self.assertTrue(cal["passed"])
            self.assertEqual(len(cal["pairs"]),3)
            self.assertTrue(against_references(refs,run("fine",self.frame(1)),cal)["passed"])
            im=self.frame(1); ImageDraw.Draw(im).rectangle((0,0,31,31),fill=(255,0,255))
            self.assertFalse(against_references(refs,run("defect",im),cal)["passed"])
            self.assertFalse(against_references(refs,run("pose",self.frame(1),5),cal)["passed"])
            refs[0]["exe_sha256"]="different"
            with self.assertRaises(ValueError): calibrate(refs)
