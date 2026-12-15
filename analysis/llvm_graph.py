"""Conservative CFG and SSA use-def extraction from compiler-emitted textual LLVM IR.

The parser intentionally supports a bounded subset; unknown control terminators,
unnamed entry blocks and unresolved operands are reported, not guessed.
"""
import re
from pathlib import Path
from .atlas_flow import analyze

MAX_BYTES=32*1024*1024
ID=r'(?:[-A-Za-z$._0-9]+|"[^"\\]*(?:\\.[^"\\]*)*")'
LOCAL=re.compile(r'%('+ID+r')')
LABEL=re.compile(r'\blabel\s+%('+ID+r')')
DEF=re.compile(r'^%('+ID+r')\s*=\s*(.*)$')
FUNCTION=re.compile(r'^define\b.*?@('+ID+r')\s*\(')
BLOCK=re.compile(r'^('+ID+r'):\s*$')
TERMINATORS={"ret","br","switch","indirectbr","invoke","resume","unreachable","callbr","catchswitch","catchret","cleanupret"}
MEMORY={"load","store","atomicrmw","cmpxchg","fence","alloca","getelementptr"}
POINTER=re.compile(r'\bptr(?:\s+addrspace\([0-9]+\))?(?:\s+(?:nonnull|noundef|nocapture|readonly|writeonly|noalias|align\s+\d+|dereferenceable\(\d+\)))*\s+%('+ID+r')')
DBG=re.compile(r'!dbg\s+!(\d+)')
DILOC=re.compile(r'^!(\d+)\s*=\s*(?:distinct\s+)?!DILocation\(line:\s*(\d+)(?:,\s*column:\s*(\d+))?')
DIRECT=re.compile(r'@('+ID+r')\s*\(')

def pointer_inputs(op,body):
    ptrs=POINTER.findall(body)
    if op in ("getelementptr","bitcast","addrspacecast"): return ptrs[:1]
    if op=="select": return ptrs if len(ptrs)==2 else []
    if op=="phi" and re.match(r'phi\s+ptr\b',body):
        return re.findall(r'\[\s*%('+ID+r')\s*,',body)
    return []

def memory_pointer(op,body):
    ptrs=POINTER.findall(body)
    if op in ("load","store"): 
        # Destination pointer follows the first comma; stored pointer values
        # are not the destination. Reject complex/unrecognized spelling.
        rest=body.split(",",1)
        if len(rest)==2:
            found=POINTER.match(rest[1].strip())
            return found[1] if found else None
        return None
    if op in ("atomicrmw","cmpxchg","getelementptr"): return ptrs[0] if ptrs else None
    return None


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
    functions={};current=None;block=None;pending=None;locations={}
    for n,raw in enumerate(p.read_text(encoding="utf-8").splitlines(),1):
        line=strip_comment(raw).strip()
        if not line: continue
        if current is None:
            loc=DILOC.match(line)
            if loc: locations[loc[1]]={"line":int(loc[2]),"column":int(loc[3] or 0)}
            m=FUNCTION.match(line)
            if not m: continue
            name=m[1]
            if name in functions: raise ValueError("Duplicate LLVM function")
            current={"name":name,"blocks":{},"edges":[],"uses":[],"memory":[],"unresolved":[],"definitions":{}}
            functions[name]=current;block=None
            # Formal arguments are tracked separately from SSA instructions.
            signature=line[m.end():].rsplit(")",1)[0]
            current["arguments"]=sorted(set(LOCAL.findall(signature)))
            current["pointer_arguments"]=sorted(set(POINTER.findall(signature)))
            current["calls"]=[]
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
        debug=DBG.search(body)
        if debug: item["debug_id"]=debug[1]
        inputs=pointer_inputs(op,body)
        if inputs: item["pointer_inputs"]=inputs
        if op in ("call","invoke","callbr"):
            target=DIRECT.search(body)
            current["calls"].append({"line":n,"block":block,"target":target[1] if target else None,"kind":"direct_candidate" if target else "indirect_or_unresolved"})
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
            current["memory"].append({"block":block,"line":n,"kind":op,"pointer":memory_pointer(op,body),"atomic":op in ("atomicrmw","cmpxchg","fence") or bool(re.search(r"\batomic\b",body))})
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
        for b in f["blocks"].values():
            for ins in b["instructions"]:
                if ins.get("debug_id") in locations: ins["debug_location_candidate"]=locations[ins["debug_id"]]
        f["flow"]=analyze(f)
    return {"functions":functions,"status":"parsed" if functions else "unverified",
            "limitations":["Textual LLVM IR subset; types, implicit block numbering and unusual multiline syntax can be unresolved.",
                           "SSA use-def is not pointer alias analysis, memory SSA, synchronization proof or source equivalence.",
                           "Debug line/column candidates may refer to inlined or header source; no source file is guessed."]}
