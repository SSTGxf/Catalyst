"""Marker-free, bounded algorithm candidates with runtime fallback.

These transformations preserve the original expression for unsupported inputs.
Builtins and exact input types are checked before selecting the fast path.
"""
import ast
import re

RULE="python_auto_stepped_sum"


def sites(path,text,Edit):
    try: root=ast.parse(text)
    except (SyntaxError,ValueError,RecursionError): return
    lines=text.splitlines(keepends=True)
    for fn in root.body:
        if not isinstance(fn,ast.FunctionDef) or fn.decorator_list or len(fn.body)!=1:
            continue
        args=fn.args
        if args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg or args.defaults:
            continue
        names=[a.arg for a in args.args]
        if len(names)!=3 or set(names)&{"sum","range","_forge_b","_forge_n","_forge_r"}: continue
        ret=fn.body[0]
        if not isinstance(ret,ast.Return) or ret.lineno<=fn.lineno or ret.end_lineno!=ret.lineno: continue
        a,b,s=names
        pattern=r"([ ]+)return sum\(range\("+r", *".join(map(re.escape,names))+r"\)\)[ \t]*(\r?\n)?"
        i=ret.lineno-1
        m=re.fullmatch(pattern,lines[i])
        if not m: continue
        indent,e=m[1],m[2] or "\n"
        # range length arithmetic avoids len(range(...)) overflow for huge ints.
        # Preserve zero-step error via original fallback, and do not touch
        # custom __index__, shadowed builtins or subclass operators.
        code=[
            f"{indent}import builtins as _forge_b{e}",
            f"{indent}if sum is _forge_b.sum and range is _forge_b.range and "+" and ".join(f"_forge_b.type({n}) is _forge_b.int" for n in names)+f" and {s} != 0:{e}",
            f"{indent}    _forge_n = max(0, ({b} - {a} + {s} - 1) // {s}) if {s} > 0 else max(0, ({a} - {b} - {s} - 1) // (-{s})){e}",
            f"{indent}    return _forge_n * (2 * {a} + (_forge_n - 1) * {s}) // 2{e}"
        ]
        # Use the verified builtin, not a potentially shadowed global.
        code[2]=code[2].replace("max(","_forge_b.max(")
        yield Edit(path,RULE+"_formula",i+1,i,i,tuple(code))

COPY_RULE="python_auto_copy_membership"

def copy_membership_sites(path,text,Edit):
    try: root=ast.parse(text)
    except (SyntaxError,ValueError,RecursionError): return
    lines=text.splitlines(keepends=True)
    for fn in root.body:
        if not isinstance(fn,ast.FunctionDef) or fn.decorator_list or len(fn.body)!=1: continue
        a=fn.args
        if a.posonlyargs or a.kwonlyargs or a.vararg or a.kwarg or a.defaults: continue
        names=[v.arg for v in a.args]
        if len(names)!=2 or set(names)&{"list","tuple","_forge_b"}: continue
        needle,items=names
        ret=fn.body[0]
        if not isinstance(ret,ast.Return) or ret.lineno<=fn.lineno or ret.end_lineno!=ret.lineno: continue
        i=ret.lineno-1
        m=re.fullmatch(r"([ ]+)return "+re.escape(needle)+r" in (list|tuple)\("+re.escape(items)+r"\)[ \t]*(\r?\n)?",lines[i])
        if not m: continue
        # Restrict to exact immutable tuple source. Mutable containers and
        # custom iterables fall back. Membership order and element comparison
        # are preserved; allocation failure timing can differ.
        indent,ctor,e=m[1],m[2],m[3] or "\n"
        if ctor!="list": continue
        code=[f"{indent}import builtins as _forge_b{e}",
              f"{indent}if list is _forge_b.list and _forge_b.type({items}) is _forge_b.tuple:{e}",
              f"{indent}    return {needle} in {items}{e}"]
        yield Edit(path,COPY_RULE+"_elide",i+1,i,i,tuple(code))
