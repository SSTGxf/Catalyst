import json
import tempfile
import unittest
from pathlib import Path
from analysis.impact import impact
from analysis.archive import Archive
from analysis.native_merge import merge

class KnowledgeTests(unittest.TestCase):
    def test_cross_file_impact(self):
        base={"revision":"old","files":{"a.py":{"blob":"a"},"b.py":{"blob":"b"},"c.py":{"blob":"c"}},
              "symbols":{},"edges":[{"from":"a.py","to":"b.py"},{"from":"c.py","to":"a.py"}]}
        new={**base,"revision":"new","files":{**base["files"],"b.py":{"blob":"x"}}}
        self.assertEqual([x["file"] for x in impact(base,new)["affected"]],["b.py","a.py","c.py"])

    def test_scoped_content_addressed_archive(self):
        with tempfile.TemporaryDirectory() as d:
            a=Archive(Path(d)/"memory.db")
            s={"project":"p","revision":"r","environment":"Fermi","workload":"scene"}
            digest=a.store(s,"failure",{"reason":"frame drops"})
            self.assertEqual(digest,a.store(s,"failure",{"reason":"frame drops"}))
            self.assertEqual(len(a.search(s,"failure")),1)
            self.assertEqual(a.search(dict(s,environment="RDNA"),"failure"),[])

    def test_merge_local_ids_not_shared(self):
        with tempfile.TemporaryDirectory() as d:
            files=[]
            for i in range(2):
                p=Path(d)/f"{i}.json"
                p.write_text(json.dumps({"kind":"TranslationUnitDecl","inner":[
                    {"kind":"FunctionDecl","id":"1","mangledName":"_Z1fv","name":"f"},
                    {"kind":"FunctionDecl","id":"2","name":"local"}]}))
                files.append(p)
            g=merge(files)
            self.assertEqual(len(g["symbols"]),3)
            self.assertEqual(len(g["symbols"]["_Z1fv"]["declarations"]),2)
