"""Reviewed, guarded Python allocation and loop-invariant hypotheses."""
import ast
import re

def sites(path,text,Edit,rules):
    try: tree=ast.parse(text)
    except (SyntaxError,ValueError,RecursionError): return
    lines=text.splitlines(keepends=True)
    for fn in tree.body:
        if not isinstance(fn,ast.FunctionDef) or fn.decorator_list or len(fn.body)!=1: continue
        a=fn.args
        if a.posonlyargs or a.kwonlyargs or a.vararg or a.kwarg or a.defaults: continue
        names=[x.arg for x in a.args]
        if set(names)&{"len","list","_catalyst_builtins","_catalyst_factor"}: continue
        ret=fn.body[0]
        if not isinstance(ret,ast.Return) or ret.lineno<=fn.lineno or ret.end_lineno!=ret.lineno: continue
        i=ret.lineno-1
        line=lines[i]
        indent=re.match(r" +",line)
        if not indent: continue
        indent=indent[0]; ending="\r\n" if line.endswith("\r\n") else "\n"
        expr=line.strip()
        guard="_catalyst_builtins"
        if "python_auto_copy_len" in rules and len(names)==1:
            n=names[0]
            if expr==f"return len(list({n}))":
                code=[f"{indent}import builtins as {guard}{ending}",
                      f"{indent}if len is {guard}.len and list is {guard}.list and ({guard}.type({n}) is {guard}.list or {guard}.type({n}) is {guard}.tuple):{ending}",
                      f"{indent}    return len({n}){ending}"]
                yield Edit(path,"python_auto_copy_len_elide",i+1,i,i,tuple(code))
        if "python_auto_invariant" in rules and len(names)==3:
            xs,x,y=names
            # Exact template and distinct local comprehension variable; arithmetic
            # is only moved for exact builtin integers. Nonmatching cases fall back.
            match=re.fullmatch(r"return \[([A-Za-z_]\w*) \* \("+re.escape(x)+r" \* "+re.escape(y)+r"\) for \1 in "+re.escape(xs)+r"\]",expr)
            if not match or match[1] in set(names)|{guard,"_catalyst_factor"}: continue
            v=match[1]
            code=[f"{indent}import builtins as {guard}{ending}",
                  f"{indent}if {guard}.type({x}) is {guard}.int and {guard}.type({y}) is {guard}.int and ({guard}.type({xs}) is {guard}.list or {guard}.type({xs}) is {guard}.tuple):{ending}",
                  f"{indent}    if not {xs}: return []{ending}",
                  f"{indent}    _catalyst_factor = {x} * {y}{ending}",
                  f"{indent}    return [{v} * _catalyst_factor for {v} in {xs}]{ending}"]
            yield Edit(path,"python_auto_invariant_hoist",i+1,i,i,tuple(code))
