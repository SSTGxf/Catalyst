import json
import tempfile
import unittest
from pathlib import Path
from analysis.native_graph import import_ast
from analysis.native_merge import merge

class NativeEventTests(unittest.TestCase):
    def test_internal_symbols_and_resolved_events(self):
        with tempfile.TemporaryDirectory() as d:
            paths=[]
            for n in range(2):
                path=Path(d)/f"unit{n}.json"
                root={"kind":"TranslationUnitDecl","inner":[
                    {"kind":"FunctionDecl","name":"local","id":"1","mangledName":"_ZL5localv","storageClass":"static","inner":[
                       {"kind":"CallExpr","inner":[{"kind":"ImplicitCastExpr","inner":[{"kind":"DeclRefExpr","referencedDecl":{"kind":"FunctionDecl","id":"3","name":"vkWaitForFences"}}]}]},
                       {"kind":"CXXNewExpr"},
                       {"kind":"CXXMemberCallExpr","inner":[{"kind":"MemberExpr","name":"Dispatch","referencedMemberDecl":"4","inner":[{"kind":"DeclRefExpr","type":{"qualType":"ID3D11DeviceContext *"},"referencedDecl":{"kind":"ParmVarDecl","id":"2","name":"ctx"}}]}]},
                       {"kind":"CXXMemberCallExpr","inner":[{"kind":"MemberExpr","name":"Dispatch","referencedMemberDecl":"5","inner":[{"kind":"DeclRefExpr","type":{"qualType":"Unrelated *"}}]}]}]},
                    {"kind":"FunctionDecl","name":"vkWaitForFences","id":"3"}]}
                path.write_text(json.dumps(root));paths.append(path)
            g=import_ast(paths[0])
            self.assertEqual(g["event_summary"]["counts"],{"wait":1,"allocate":1,"dispatch":1})
            m=merge(paths)
            self.assertEqual(len([x for x in m["symbols"] if x.endswith(":_ZL5localv")]),2)
            self.assertEqual(len(m["events"]),6)
            self.assertEqual(len({e["references"][0]["id"] for e in m["events"] if e["category"]=="dispatch"}),2)
