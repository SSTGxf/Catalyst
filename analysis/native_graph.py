"""Import compiler-produced Clang JSON ASTs without executing source or build commands."""
import json
from pathlib import Path
from .native_events import classify,summarize

MAX_AST_BYTES = 64 * 1024 * 1024
FUNCTIONS = {"FunctionDecl", "CXXMethodDecl", "CXXConstructorDecl", "CXXDestructorDecl",
             "CXXConversionDecl"}


def import_ast(path):
    path = Path(path)
    if path.stat().st_size > MAX_AST_BYTES:
        raise ValueError("AST exceeds size budget")
    root = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(root, dict) or root.get("kind") != "TranslationUnitDecl":
        raise ValueError("Expected Clang translation-unit JSON")
    symbols, calls, declarations, unresolved, events = {}, [], {}, [], []
    def visit(node, owner=None, file=None, internal=False):
        if not isinstance(node, dict):
            return
        kind = node.get("kind")
        loc = node.get("loc", {})
        file = loc.get("file", file) if not any(k in loc for k in ("spellingLoc","expansionLoc","includedFrom")) else None
        internal = internal or (kind=="NamespaceDecl" and not node.get("name"))
        if kind in FUNCTIONS:
            identity = node.get("id")
            key = node.get("mangledName") or identity
            if isinstance(key, str) and isinstance(identity, str):
                declarations[identity] = key
                symbols.setdefault(key, {"name": node.get("name"), "file": file,
                                        "line": loc.get("line"), "offset":loc.get("offset"), "end_offset":node.get("range",{}).get("end",{}).get("offset"), "end": node.get("range",{}).get("end",{}).get("line"), "kind": kind,
                                        "internal_linkage": internal or node.get("storageClass")=="static" and kind=="FunctionDecl",
                                        "compiler_identity": bool(node.get("mangledName"))})
                owner = key
        if owner and kind in ("CallExpr", "CXXMemberCallExpr", "CXXOperatorCallExpr"):
            # Only inspect the callee expression, not calls in its arguments.
            children = node.get("inner", [])
            target = None
            stack = children[:1]
            while stack:
                callee = stack.pop()
                ref = callee.get("referencedDecl", {})
                if ref.get("kind") in FUNCTIONS:
                    target = ref.get("id")
                    break
                if callee.get("kind") == "MemberExpr":
                    target = callee.get("referencedMemberDecl")
                    if target:
                        break
                if callee.get("kind") in ("ImplicitCastExpr", "ParenExpr", "DeclRefExpr"):
                    stack.extend(callee.get("inner", []))
            calls.append((owner, target, node.get("range", {}).get("begin", {}).get("line")))
        if owner:
            event=classify(node)
            if event:
                events.append({**event,"owner":owner,"file":file,"line":node.get("range",{}).get("begin",{}).get("line")})
        for child in node.get("inner", []):
            visit(child, owner, file, internal)
    visit(root)
    edges = []
    for owner, target, line in calls:
        if target in declarations:
            edges.append({"from":owner,"to":declarations[target],"kind":"compiler_call_candidate","line":line})
        else:
            unresolved.append({"from":owner,"line":line,"kind":"unresolved_call"})
    return {"symbols":symbols,"edges":edges,"unresolved":unresolved,"events":events,"event_summary":summarize(events),
            "limitations":["Clang JSON from a trusted producer; indirect and virtual dispatch are not fully resolved.",
                           "Source locations omitted by Clang may be incomplete; no alias or lifetime proof.",
                           "Unmangled AST identifiers are local to this translation unit."]}
