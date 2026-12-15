import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from integration.evidence_publish import payload,publish

class EvidenceTests(unittest.TestCase):
    def test_privacy_and_approval(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"report.json"
            p.write_text(json.dumps({"status":"failed","secret":"PRIVATE_PATH","comparison":{"phases":[{"name":"initial","status":"failed","checks":[{"metric":"displayed_fps","status":"failed","baseline":30,"candidate":1,"path":"PRIVATE_PATH"}]}]}}))
            body,digest=payload(p,"owner/evidence")
            self.assertNotIn(b"PRIVATE_PATH",body)
            with patch("integration.evidence_publish.api") as api:
                with self.assertRaises(ValueError): publish(p,"owner/evidence","bad")
                api.assert_not_called()
                api.return_value={"private":False,"full_name":"owner/evidence"}
                with self.assertRaises(ValueError): publish(p,"owner/evidence",digest)
                self.assertEqual(api.call_count,1)
                api.side_effect=[{"private":True,"full_name":"owner/evidence"},{"commit":{"sha":"abc"}}]
                self.assertEqual(publish(p,"owner/evidence",digest)["status"],"published")
