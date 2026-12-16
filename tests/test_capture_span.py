import tempfile
import unittest
from pathlib import Path
from profiling.gpu.display import capture_span
from runtime.physical_compare import metrics


class CaptureSpanTests(unittest.TestCase):
    def test_qpc_duration(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"capture.csv"
            p.write_text("ProcessID,SwapChainAddress,QPCTime\n42,0xabc,1000\n42,0xabc,21000\n99,0xabc,100000\n")
            self.assertEqual(capture_span(p,42,"0xabc",qpc_frequency=1000),20)

    def test_bursty_frames_not_rewarded(self):
        result={"status":"measured","capture_seconds":20,
                "game":{"selected":{"displayed_fps":30}},
                "sidecar":{"status":"measured","coverage":1,"generated_displayed_fps":30,
                           "displayed_by_kind":{"midpoint":15},
                           "display":{"selected":{"unknown_count":0,"displayed_fps":60,
                           "displayed_count":30,"dropped_fraction":0,"display_p95_ms":16.7}}}}
        m=metrics(result)
        self.assertEqual(m["displayed_fps"],1.5)
        self.assertEqual(m["generated_displayed_fps"],.75)
