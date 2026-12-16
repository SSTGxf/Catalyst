"""Native allocation hypotheses for exact, compiler-verified append-only loops.

Only a canonical std::vector<unsigned> return function qualifies. A bounded
reserve is a performance hypothesis; allocation-failure timing is not identical.
"""
import re
from .rules import Edit

IDENT=r"[A-Za-z_][A-Za-z0-9_]*"
SHAPE=re.compile(
    r"std::vector<unsigned(?: int)?>[ \t]+(?P<fn>"+IDENT+r")\(unsigned(?: int)?[ \t]+(?P<n>"+IDENT+r")\)[ \t]*\{\n"
    r"(?P<indent>[ ]+)std::vector<unsigned(?: int)?>[ \t]+(?P<out>"+IDENT+r");\n"
    r"(?P=indent)for \(unsigned(?: int)? (?P<i>"+IDENT+r") = 0; (?P=i) < (?P=n); \+\+(?P=i)\) \{\n"
    r"(?P=indent)[ ]+(?P=out)\.push_back\((?P=i)\);\n"
    r"(?P=indent)\}\n(?P=indent)return (?P=out);\n\}"
)
VECTOR="std::vector<unsigned int>"


def nodes(node):
    yield node
    for c in node.get("inner",[]):
        yield from nodes(c)


def refs(node):
    return [c.get("referencedDecl",{}).get("id") for c in nodes(node) if c.get("kind")=="DeclRefExpr"]


def reserve_edit(path,text,fn,bounds):
    a,b=bounds
    m=SHAPE.fullmatch(text[a:b])
    if not m or len({m["n"],m["out"],m["i"]})!=3 or fn.get("name")!=m["fn"]: return None
    children=fn.get("inner",[])
    params=[x for x in children if x.get("kind")=="ParmVarDecl"]
    body=[x for x in children if x.get("kind")=="CompoundStmt"]
    if len(params)!=1 or len(body)!=1: return None
    param=params[0]
    if param.get("name")!=m["n"] or param.get("type",{}).get("qualType")!="unsigned int": return None
    stmts=body[0].get("inner",[])
    if [x.get("kind") for x in stmts]!=["DeclStmt","ForStmt","ReturnStmt"]: return None
    declaration,loop,ret=stmts
    locals_=[x for x in declaration.get("inner",[]) if x.get("kind")=="VarDecl"]
    if len(locals_)!=1: return None
    out=locals_[0]
    if out.get("name")!=m["out"] or out.get("type",{}).get("qualType")!=VECTOR: return None
    if fn.get("type",{}).get("qualType")!=VECTOR+" (unsigned int)": return None
    if not all(isinstance(x.get("id"),str) for x in (param,out)): return None
    index=[x for x in nodes(loop) if x.get("kind")=="VarDecl"]
    if len(index)!=1 or index[0].get("name")!=m["i"] or index[0].get("type",{}).get("qualType")!="unsigned int" or not isinstance(index[0].get("id"),str): return None
    index=index[0]
    calls=[x for x in nodes(loop) if x.get("kind") in ("CallExpr","CXXMemberCallExpr","CXXOperatorCallExpr")]
    if len(calls)!=1 or calls[0].get("kind")!="CXXMemberCallExpr": return None
    member=[x for x in nodes(calls[0]) if x.get("kind")=="MemberExpr"]
    if len(member)!=1 or member[0].get("name")!="push_back" or refs(member[0])!=[out["id"]] or refs(calls[0])!=[out["id"],index["id"]]: return None
    if refs(ret)!=[out["id"]]: return None
    comparisons=[x for x in nodes(loop) if x.get("kind")=="BinaryOperator" and x.get("opcode")=="<"]
    if len(comparisons)!=1 or refs(comparisons[0])!=[index["id"],param["id"]]: return None
    # Insert after vector construction. Reserve at most 1 Mi elements; larger
    # inputs retain original growth policy. No change to loop or return value.
    i=text.count("\n",0,a+m.group().index("for ("))
    line=f'{m["indent"]}if ({m["n"]} <= 1048576u) {m["out"]}.reserve({m["n"]});\n'
    return Edit(path,"native_context_vector_reserve",i+1,i,i,(line,))
