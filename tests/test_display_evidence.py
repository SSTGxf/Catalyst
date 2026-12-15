import tempfile
import unittest
from pathlib import Path
from profiling.gpu.display import analyze


class DisplayEvidenceTests(unittest.TestCase):
    def evidence(self, rows):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        path = Path(directory.name) / "capture.csv"
        path.write_text("ProcessID,SwapChainAddress,Dropped,msUntilDisplayed,msBetweenDisplayChange\n" + "\n".join(rows), encoding="utf-8")
        return path

    def test_zero_address_does_not_poison_primary_chain(self):
        path = self.evidence(["42,0x123,0,10,20"] * 4 + ["42,0x0,1,,", "99,0x456,0,10,10"])
        report = analyze(path, 42)
        self.assertEqual(report["status"], "measured")
        self.assertEqual(report["selected_chain"], "0x123")
        self.assertEqual(report["selected"]["displayed_fps"], 50)
        self.assertEqual(report["chains"]["0x0"]["dropped_count"], 1)

    def test_dropped_frames_not_counted_as_displayed(self):
        path = self.evidence(["42,0x123,0,10,1000"] * 4 + ["42,0x123,1,10,20"] * 36)
        report = analyze(path, 42)["selected"]
        self.assertEqual(report["displayed_fps"], 1)
        self.assertEqual(report["displayed_count"], 4)
        self.assertEqual(report["dropped_fraction"], .9)

    def test_multiple_real_chains_require_explicit_selection(self):
        path = self.evidence(["42,0x123,0,10,20"] * 4 + ["42,0x456,0,10,40"] * 4)
        self.assertEqual(analyze(path, 42)["status"], "unverified")
        self.assertEqual(analyze(path, 42, "0x456")["selected"]["displayed_fps"], 25)
        self.assertEqual(analyze(path, 42, "0x999")["status"], "unverified")

    def test_missing_display_evidence_fails_closed(self):
        path = self.evidence(["42,0x123,0,,20"] * 4)
        report = analyze(path, 42)
        self.assertEqual(report["status"], "unverified")
        self.assertEqual(report["selected"]["unknown_count"], 4)
        self.assertIsNone(report["selected"]["displayed_fps"])

    def test_invalid_flag_rejected(self):
        with self.assertRaises(ValueError):
            analyze(self.evidence(["42,0x123,2,10,20"]), 42)
