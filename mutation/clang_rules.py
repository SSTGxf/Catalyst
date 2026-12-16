"""Narrow AST-verified C++ rewrite. No project commands or includes are executed."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

MARK="// catalyst:unsigned-div"
def unsigned_div_sites(path,text,Edit,automatic=False,multiply=False):
    # Deliberately limited to standalone ASCII C++ TUs. No macros or includes.
    if (not automatic and MARK not in text) or not text.isascii() or "#" in text or len(text)>64000: return
    operators=r"[*]" if multiply else r"[/%]"
    if automatic and not re.search(r"\b[A-Za-z_]\w*\s*"+operators+r"\s*[1-9]\d*[uU]\b",text): return
    if Path(path).suffix.lower() not in (".cpp",".cc",".cxx"): return
    clang=shutil.which("clang++")
    if not clang: return
    lines=text.splitlines(keepends=True)
    offsets=[]; pos=0
    for line in lines: offsets.append(pos); pos+=len(line)
    marked=set(range(len(lines))) if automatic else {i+1 for i,line in enumerate(lines[:-1]) if line.strip()==MARK}
    if not marked: return
    with tempfile.TemporaryDirectory(prefix="catalyst-ast-") as td:
        source=Path(td)/"source.cpp"; source.write_bytes(text.encode("ascii"))
        try:
            with tempfile.TemporaryFile() as out:
                p=subprocess.run([clang,"-std=c++17","-fsyntax-only","-Xclang","-ast-dump=json",str(source)],
                    cwd=td,stdin=subprocess.DEVNULL,stdout=out,stderr=subprocess.DEVNULL,timeout=10)
                if p.returncode or out.tell()>8*1024*1024: return
                out.seek(0); root=json.load(out)
        except (OSError,ValueError,subprocess.TimeoutExpired): return
    def walk(node):
        if not isinstance(node,dict): return
        yield node
        for child in node.get("inner",[]): yield from walk(child)
    edits={}
    for n in walk(root):
        if n.get("kind")!="BinaryOperator" or n.get("opcode") not in (("*",) if multiply else (("/", "%") if automatic else ("/",))) or n.get("type",{}).get("qualType")!="unsigned int": continue
        children=n.get("inner",[])
        if len(children)!=2: continue
        lhs,rhs=children
        if lhs.get("kind")!="ImplicitCastExpr" or lhs.get("castKind")!="LValueToRValue" or lhs.get("type",{}).get("qualType")!="unsigned int": continue
        args=lhs.get("inner",[])
        if len(args)!=1 or args[0].get("kind")!="DeclRefExpr": continue
        if args[0].get("referencedDecl",{}).get("type",{}).get("qualType")!="unsigned int": continue
        if rhs.get("kind")!="IntegerLiteral" or rhs.get("type",{}).get("qualType")!="unsigned int": continue
        try: divisor=int(rhs["value"])
        except (KeyError,ValueError,TypeError): continue
        if not 2<=divisor<=2**31 or divisor&(divisor-1): continue
        loc=n.get("range",{}); start=loc.get("begin",{}).get("offset"); end=loc.get("end",{}).get("offset"); size=loc.get("end",{}).get("tokLen")
        if not all(type(x) is int for x in (start,end,size)): continue
        end+=size
        i=next((i for i in marked if offsets[i]<=start<end<=offsets[i]+len(lines[i])),None)
        if i is None: continue
        match=re.fullmatch(r"([A-Za-z_][A-Za-z_0-9]*)\s*([/%*])\s*([1-9][0-9]*)[uU]",text[start:end])
        if not match or int(match[3])!=divisor or match[2]!=n["opcode"]: continue
        op=" >> "+str(divisor.bit_length()-1) if n["opcode"] in ("/","*") else " & "+str(divisor-1)
        if multiply: op=" << "+str(divisor.bit_length()-1)
        replacement=text[offsets[i]:start]+"("+match[1]+op+"u)"+text[end:offsets[i]+len(lines[i])]
        # Reject ambiguous multiple edits at one marked line.
        if i in edits: edits[i]=None
        else: edits[i]=Edit(path,"cpp_auto_unsigned_mul_pow2_shift" if multiply else ("cpp_auto_unsigned_pow2_"+("shift" if n["opcode"]=="/" else "mask")) if automatic else "cpp_unsigned_div_pow2_shift",i+1 if automatic else i,i,i+1,(replacement,))
    for i in sorted(edits):
        if edits[i] is not None: yield edits[i]
