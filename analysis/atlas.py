"""Revision-pinned source inventory and conservative Python semantic index."""
import ast
from pathlib import Path, PurePosixPath
from integration.discovery import tree, read_git, LANGUAGES, MAX_FILES, MAX_SCAN_BYTES, MAX_FILE_BYTES
import re

INCLUDE = re.compile(r'^\s*#\s*include\s*"([^"\n]+)"', re.M)


def index(repo, revision="HEAD"):
    sha, entries, ignored = tree(Path(repo).resolve(), revision)
    modules = {}
    parsed = {}
    files = {}
    symbols = {}
    edges = []
    unresolved = []
    budget = MAX_SCAN_BYTES
    for path, (oid, size) in sorted(entries.items()):
        suffix = PurePosixPath(path).suffix.lower()
        if suffix not in LANGUAGES:
            continue
        if len(files) >= MAX_FILES or size > MAX_FILE_BYTES or size > budget:
            ignored += 1
            continue
        budget -= size
        info = {"blob": oid, "language": LANGUAGES[suffix], "status": "inventory"}
        files[path] = info
        try:
            source = read_git(repo, "cat-file", "blob", oid, limit=MAX_FILE_BYTES).decode("utf-8")
            if suffix == ".py":
                root = ast.parse(source, filename=path)
                parsed[path] = root
                parts = list(PurePosixPath(path).with_suffix("").parts)
                if parts[-1] == "__init__":
                    parts.pop()
                module = ".".join(parts)
                modules.setdefault(module, []).append(path)
                info["module"] = module
                info["status"] = "parsed"
            elif info["language"] in ("C/C++", "shader", "CUDA"):
                # Include evidence is lexical, not compiler-resolved.
                for match in INCLUDE.finditer(source):
                    target = str(PurePosixPath(path).parent / match[1])
                    if target in entries:
                        edges.append({"kind": "quoted_include_candidate", "from": path, "to": target,
                                      "line": source.count("\n", 0, match.start()) + 1})
                    else:
                        unresolved.append({"file": path, "name": match[1], "kind": "include"})
                info["status"] = "lexical_only"
        except (UnicodeError, SyntaxError, ValueError, RecursionError) as exc:
            info.update(status="unparsed", error=str(exc)[:256])
    definitions = {}
    for path, root in parsed.items():
        by_name = {}
        for node in root.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                ident = f"{path}:{node.lineno}:{node.name}"
                symbols[ident] = {"file": path, "name": node.name, "line": node.lineno,
                                  "end": node.end_lineno, "kind": type(node).__name__}
                by_name.setdefault(node.name, []).append(ident)
        definitions[path] = by_name
    for path, root in parsed.items():
        bindings = {}
        for node in root.body:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    targets = modules.get(alias.name, [])
                    if alias.asname and len(targets) == 1:
                        bindings.setdefault(alias.asname, []).append((targets[0], None))
                    if len(targets) == 1:
                        edges.append({"kind": "import_candidate", "from": path, "to": targets[0], "line": node.lineno})
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                targets = modules.get(node.module or "", [])
                if len(targets) == 1:
                    edges.append({"kind": "import_candidate", "from": path, "to": targets[0], "line": node.lineno})
                    for alias in node.names:
                        if alias.name != "*":
                            bindings.setdefault(alias.asname or alias.name, []).append((targets[0], alias.name))
        for node in root.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            origin = f"{path}:{node.lineno}:{node.name}"
            for call in (n for n in ast.walk(node) if isinstance(n, ast.Call)):
                name = ast.unparse(call.func)
                candidates = []
                if isinstance(call.func, ast.Name):
                    candidates += definitions[path].get(name, [])
                    for target, symbol in bindings.get(name, []):
                        candidates += definitions[target].get(symbol, [])
                elif isinstance(call.func, ast.Attribute) and isinstance(call.func.value, ast.Name):
                    for target, symbol in bindings.get(call.func.value.id, []):
                        if symbol is None:
                            candidates += definitions[target].get(call.func.attr, [])
                if len(candidates) == 1:
                    edges.append({"kind": "static_call_candidate", "from": origin, "to": candidates[0], "line": call.lineno})
                else:
                    unresolved.append({"file": path, "name": name, "kind": "call", "line": call.lineno})
    return {"schema": 1, "revision": sha, "files": files, "symbols": symbols, "edges": edges,
            "unresolved": unresolved, "ignored": ignored,
            "limitations": ["Python top-level definitions and static candidate bindings only; shadowing, relative imports and dynamic dispatch are not resolved.",
                            "C/C++ and shader includes are lexical candidates, not compiler semantics.",
                            "Call candidates cannot authorize semantics-changing rewrites."]}
