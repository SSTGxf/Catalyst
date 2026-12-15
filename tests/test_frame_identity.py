import tempfile
import unittest
from pathlib import Path
from profiling.gpu.frame_identity import correlate


class CorrelationTests(unittest.TestCase):
    def test_join_separates_generated_drops_and_zero_chain(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d); etw=p/"e.csv"; trace=p/"t.csv"; content=p/"c.csv"
            etw.write_text("ProcessID,SwapChainAddress,QPCTime,Dropped,msUntilDisplayed,msBetweenDisplayChange\n"
                           "42,0x123,11,0,10,20\n42,0x123,21,0,10,20\n42,0x123,31,1,,\n"
                           "42,0x123,41,0,10,20\n42,0x123,51,0,10,20\n42,0x0,61,1,,\n")
            trace.write_text("pid,present_id,kind,qpc_begin,qpc_end,accepted\n"
                             "42,1,real,10,12,1\n42,2,midpoint,20,22,1\n42,3,midpoint,30,32,1\n"
                             "42,4,real,40,42,1\n42,5,real,50,52,1\n")
            content.write_text("present_id,pixels,different_prev,different_next\n2,100,25,30\n")
            r=correlate(etw,trace,42,content=content)
            self.assertEqual(r["status"],"measured")
            self.assertEqual(r["displayed_by_kind"],{"real":3,"midpoint":1,"repeat":0})
            self.assertEqual(r["dropped_by_kind"]["midpoint"],1)
            self.assertEqual(r["generated_displayed_fps"],12.5)
            self.assertEqual(r["distinct_sampled_midpoints"],1)
            trace.write_text("pid,present_id,kind,qpc_begin,qpc_end,accepted\n42,1,real,10,12,1\n")
            self.assertEqual(correlate(etw,trace,42)["status"],"unverified")
