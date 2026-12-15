"""Conservative CFG and SSA use-def extraction from compiler-emitted textual LLVM IR.

The parser intentionally supports a bounded subset; unknown control terminators,
unnamed entry blocks and unresolved operands are reported, not guessed.
"""
import re
from pathlib import Path

MAX_BYTES=32*1024*1024
ID=r'(?:[-A-Za-z$._0-9]+|"[^"\\]*(?:\\.[^"\\]*)*")'
LOCAL=re.compile(r'%('+ID+r')')
LABEL=re.compile(r'\blabel\s+%('+ID+r')')
DEF=re.compile(r'^%('+ID+r')\s*=\s*(.*)$')
FUNCTION=re.compile(r'^define\b.*?@('+ID+r')\s*\(')
BLOCK=re.compile(r'^('+ID+r'):\s*$')
TERMINATORS={"ret","br","switch","indirectbr","invoke","resume","unreachable","callbr","catchswitch","catchret","cleanupret"}
MEMORY={"load","store","atomicrmw","cmpxchg","fence","alloca","getelementptr"}


def strip_comment(line):
    # Semicolons inside quoted names or string literals are not comments.
    quoted=False;escaped=False
    for i,c in enumerate(line):
        if escaped: escaped=False;continue
        if quoted and c=="\\": escaped=True;continue
        if c=='"': quoted=not quoted
        elif c==";" and not quoted: return line[:i]
    return line


def parse(path):
    p=Path(path)
    if p.stat().st_size>MAX_BYTES: raise ValueError("LLVM IR exceeds size budget")
    functions={};current=None;block=None;pending=None
    for n,raw in enumerate(p.read_text(encoding="utf-8").splitlines(),1):
        line=strip_comment(raw).strip()
        if not line: continue
        if current is None:
            m=FUNCTION.match(line)
            if not m: continue
            name=m[1]
            if name in functions: raise ValueError("Duplicate LLVM function")
            current={"name":name,"blocks":{},"edges":[],"uses":[],"memory":[],"unresolved":[],"definitions":{}}
            functions[name]=current;block=None
            # Formal arguments are tracked separately from SSA instructions.
            signature=line[m.end():].rsplit(")",1)[0]
            current["arguments"]=sorted(set(LOCAL.findall(signature)))
            continue
        if line=="}":
            if pending: current["unresolved"].append({"line":pending[0],"reason":"Incomplete multiline terminator"})
            pending=None;current=None;block=None;continue
        if pending:
            start,body=pending
            body+=" "+line
            if body.count("[")>body.count("]"):
                pending=(start,body);continue
            if body.split()[0] in ("invoke","callbr") and "unwind label" not in body and body.split()[0]=="invoke":
                pending=(start,body);continue
            n,line=start,body;pending=None
        m=BLOCK.fullmatch(line)
        if m:
            block=m[1]
            if block in current["blocks"]: raise ValueError("Duplicate LLVM block")
            current["blocks"][block]={"instructions":[],"terminator":None}
            continue
        if block is None:
            block="<implicit-entry>"
            current["blocks"][block]={"instructions":[],"terminator":None}
        m=DEF.match(line)
        ident,body=(m[1],m[2]) if m else (None,line)
        op=body.split()[0]
        if op in ("tail","musttail","notail"):
            op=body.split()[1] if len(body.split())>1 else "unknown"
        if op in ("switch","indirectbr","callbr","catchswitch") and body.count("[")>body.count("]"):
            pending=(n,line);continue
        if op=="invoke" and "unwind label" not in body:
            pending=(n,line);continue
        item={"line":n,"opcode":op,"result":ident}
        b=current["blocks"][block]
        if b["terminator"] is not None:
            current["unresolved"].append({"line":n,"reason":"Instruction after terminator"})
        b["instructions"].append(item)
        if ident:
            if ident in current["definitions"]: raise ValueError("Duplicate SSA definition")
            current["definitions"][ident]={"block":block,"line":n,"opcode":op}
        # Block references are control operands, not SSA data dependencies.
        operands=LABEL.sub("",body)
        # Phi labels are not explicit 'label' operands.
        if op=="phi": operands=re.sub(r',\s*%'+ID+r'\s*\]',']',operands)
        for value in LOCAL.findall(operands):
            current["uses"].append({"value":value,"block":block,"line":n,"result":ident})
        if op in MEMORY:
            current["memory"].append({"block":block,"line":n,"kind":op})
        if op in TERMINATORS:
            b["terminator"]=op
            for target in LABEL.findall(body):
                current["edges"].append({"from":block,"to":target,"line":n,"kind":op})
    if current is not None: raise ValueError("Unclosed LLVM function")
    for f in functions.values():
        for name,b in f["blocks"].items():
            if b["terminator"] is None:
                f["unresolved"].append({"block":name,"reason":"No recognized terminator"})
        for e in f["edges"]:
            if e["to"] not in f["blocks"]:
                f["unresolved"].append({"line":e["line"],"reason":"Unresolved control target","target":e["to"]})
        for use in f["uses"]:
            v=use["value"]
            use["definition"]=f["definitions"].get(v)
            use["argument"]=v in f["arguments"]
            if use["definition"] is None and not use["argument"]:
                f["unresolved"].append({"line":use["line"],"reason":"Unresolved local operand","value":v})
        f["status"]="partial" if f["unresolved"] else "parsed"
    return {"functions":functions,"status":"parsed" if functions else "unverified",
            "limitations":["Textual LLVM IR subset; types, implicit block numbering and unusual multiline syntax can be unresolved.",
                           "SSA use-def is not pointer alias analysis, memory SSA, synchronization proof or source equivalence.",
                           "Compiler IR provenance and source mapping must be established independently."]}
