"""Conservative shader interface and synchronization inventory."""
import re
from pathlib import Path

COMMENTS=re.compile(r'//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"')
BIND=re.compile(r'\b([A-Za-z_]\w*(?:\s*<[^;{}\n]+>)?)\s+([A-Za-z_]\w*)\s*:\s*register\(\s*([tubs])(\d+)(?:\s*,\s*space(\d+))?\s*\)')
GROUP=re.compile(r'\[\s*numthreads\(\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+)\s*\)\s*\]')
LAYOUT=re.compile(r'\blayout\s*\(([^()\n]+)\)')
SHARED=re.compile(r'\b(?:groupshared|shared)\s+([A-Za-z_]\w*)\s+([A-Za-z_]\w*)')
BARRIER=re.compile(r'\b(barrier|memoryBarrier\w*|GroupMemoryBarrier\w*|DeviceMemoryBarrier\w*|AllMemoryBarrier\w*)\s*\(')

def source_inventory(source):
    text=COMMENTS.sub(lambda m:"".join("\n" if c=="\n" else " " for c in m[0]),source)
    rows=[]
    for m in BIND.finditer(text):
        rows.append({"kind":"register_binding","type":m[1],"name":m[2],"register_class":m[3],"slot":int(m[4]),"space":int(m[5] or 0),"line":text.count("\n",0,m.start())+1})
    for m in GROUP.finditer(text):
        rows.append({"kind":"local_size","size":[int(v) for v in m.groups()],"line":text.count("\n",0,m.start())+1})
    for m in LAYOUT.finditer(text):
        values={k:int(v) for k,v in re.findall(r'\b(binding|set|location|local_size_[xyz])\s*=\s*(\d+)\b',m[1])}
        if values: rows.append({"kind":"layout_candidate","values":values,"line":text.count("\n",0,m.start())+1})
    for m in SHARED.finditer(text):
        rows.append({"kind":"shared_storage","type":m[1],"name":m[2],"line":text.count("\n",0,m.start())+1})
    for m in BARRIER.finditer(text):
        rows.append({"kind":"barrier_candidate","name":m[1],"line":text.count("\n",0,m.start())+1})
    return sorted(rows,key=lambda x:x["line"])[:4000]

ROW=re.compile(r'^(?:(%[A-Za-z0-9_.$-]+)\s*=\s*)?(Op[A-Za-z0-9_]+)(?:\s+(.*))?$')
ARG=re.compile(r'"(?:\\.|[^"\\])*"|\S+')

def spirv(path):
    p=Path(path)
    if p.stat().st_size>16*1024*1024: raise ValueError("SPIR-V disassembly exceeds budget")
    entries=[];modes=[];variables={};decorations={};events=[];blocks={};edges=[];current=None;block=None;unknown=[]
    for n,raw in enumerate(p.read_text(encoding="utf-8").splitlines(),1):
        text=raw.strip()
        if not text or text.startswith(";"): continue
        m=ROW.fullmatch(text)
        if not m:
            unknown.append(n);continue
        ident,op,args=m[1],m[2],ARG.findall(m[3] or "")
        if op=="OpEntryPoint" and len(args)>=3: entries.append({"model":args[0],"function":args[1],"name":args[2],"interfaces":args[3:]})
        elif op in ("OpExecutionMode","OpExecutionModeId") and len(args)>=2: modes.append({"function":args[0],"mode":args[1],"operands":args[2:]})
        elif op=="OpDecorate" and len(args)>=2: decorations.setdefault(args[0],[]).append({"kind":args[1],"operands":args[2:]})
        elif op=="OpVariable" and ident and len(args)>=2: variables[ident]={"type":args[0],"storage_class":args[1],"function":current}
        elif op=="OpFunction" and ident: current=ident;block=None
        elif op=="OpFunctionEnd": current=None;block=None
        elif op=="OpLabel" and ident and current: block=ident;blocks[block]={"function":current,"line":n}
        elif op.startswith("OpAtomic") or op in ("OpControlBarrier","OpMemoryBarrier","OpMemoryNamedBarrier"):
            events.append({"opcode":op,"function":current,"block":block,"line":n,"operands":args})
        elif block and op in ("OpBranch","OpBranchConditional","OpSwitch"):
            targets=args[:1] if op=="OpBranch" else args[1:3] if op=="OpBranchConditional" else args[1:2]+args[3::2]
            edges.extend({"from":block,"to":target,"kind":op,"line":n} for target in targets)
    for ident,row in variables.items(): row["decorations"]=decorations.get(ident,[])
    unresolved=sorted({e["to"] for e in edges if e["to"] not in blocks})
    return {"status":"parsed" if entries and not unknown and not unresolved else "partial","entry_points":entries,"execution_modes":modes,
            "variables":variables,"events":events,"blocks":blocks,"edges":edges,"unresolved_lines":unknown[:1000],"unresolved_targets":unresolved,
            "limitations":["Disassembly inventory, not full shader reflection or SPIR-V validation.","Bindings and barriers do not prove host compatibility or memory ordering."]}
