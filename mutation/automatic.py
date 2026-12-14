"""Narrow marker-free Python hypotheses; explicit site review remains mandatory."""
import ast
import re

RULE="python_auto_range_sum"

def range_sum_sites(path,text,Edit):
    try:
        tree=ast.parse(text)
    except (SyntaxError,ValueError,RecursionError):
        return
    lines=text.splitlines(keepends=True)
    for fn in tree.body:
        if not isinstance(fn,ast.FunctionDef) or fn.decorator_list or len(fn.body)!=1:
            continue
        args=fn.args
        if args.posonlyargs or args.kwonlyargs or args.vararg or args.kwarg or args.defaults:
            continue
        names=[a.arg for a in args.args]
        if len(names) not in (1,2) or set(names)&{"sum","range","_catalyst_builtins"}:
            continue
        ret=fn.body[0]
        if not isinstance(ret,ast.Return) or ret.lineno<=fn.lineno or ret.end_lineno!=ret.lineno:
            continue
        call=ret.value
        if not isinstance(call,ast.Call) or not isinstance(call.func,ast.Name) or call.func.id!="sum" or len(call.args)!=1 or call.keywords:
            continue
        inner=call.args[0]
        if not isinstance(inner,ast.Call) or not isinstance(inner.func,ast.Name) or inner.func.id!="range" or inner.keywords:
            continue
        if len(inner.args)!=len(names) or any(not isinstance(a,ast.Name) or a.id!=n for a,n in zip(inner.args,names)):
            continue
        i=ret.lineno-1
        line=lines[i]
        if i>0 and lines[i-1].strip()=="# catalyst:range-sum":
            continue
        match=re.fullmatch(r"([ ]+)return sum\(range\("+r", *".join(re.escape(n) for n in names)+r"\)\)[ \t]*(\r?\n)?",line)
        if not match:
            continue
        indent=match[1]
        newline=match[2] or "\n"
        guard=" and ".join(f"_catalyst_builtins.type({n}) is _catalyst_builtins.int" for n in names)
        lo,hi=("0",names[0]) if len(names)==1 else tuple(names)
        code=[f"{indent}import builtins as _catalyst_builtins{newline}",
              f"{indent}if sum is _catalyst_builtins.sum and range is _catalyst_builtins.range and {guard}:{newline}",
              f"{indent}    return ({hi} - {lo}) * ({lo} + {hi} - 1) // 2 if {hi} > {lo} else 0{newline}"]
        yield Edit(path,RULE+"_formula",i+1,i,i,tuple(code))
