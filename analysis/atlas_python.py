"""Static Python declaration, binding and local access candidates; no code execution."""
import ast
from collections import defaultdict

SCOPES=(ast.FunctionDef,ast.AsyncFunctionDef,ast.ClassDef)
BARRIERS=(ast.Lambda,ast.ListComp,ast.SetComp,ast.DictComp,ast.GeneratorExp)
MAX_NODES=60000

def dotted(node):
    if isinstance(node,ast.Name): return node.id
    if isinstance(node,ast.Attribute):
        base=dotted(node.value)
        return base+"."+node.attr if base else None
    return None

def summarize(source,path):
    root=ast.parse(source,filename=path)
    if sum(1 for _ in ast.walk(root))>MAX_NODES: raise ValueError("Python AST node budget exceeded")
    scopes={};symbols={};calls=[];accesses=[];unknown=[]
    def visit_scope(node,owner,parent,qual):
        bindings=defaultdict(list);scope={"parent":parent,"kind":type(node).__name__,"bindings":bindings,"opaque":False}
        scopes[owner]=scope
        if isinstance(node,(ast.FunctionDef,ast.AsyncFunctionDef)):
            a=node.args
            for arg in [*a.posonlyargs,*a.args,*a.kwonlyargs,*([a.vararg] if a.vararg else []),*([a.kwarg] if a.kwarg else [])]:
                bindings[arg.arg].append({"kind":"parameter"})
        def visit(n,conditional=False):
            if isinstance(n,SCOPES):
                key=f"{path}:{n.lineno}:{n.name}"
                name=qual+"."+n.name if qual else n.name
                symbols[key]={"file":path,"name":n.name,"qualified_name":name,"line":n.lineno,"end":n.end_lineno,"kind":type(n).__name__,"parent":owner}
                bindings[n.name].append({"kind":"symbol","target":key,"conditional":conditional})
                visit_scope(n,key,owner,name)
                # Defaults/decorators execute in outer scope, not child.
                for expr in n.decorator_list: visit(expr,conditional)
                if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)):
                    for expr in [*n.args.defaults,*[x for x in n.args.kw_defaults if x is not None]]: visit(expr,conditional)
                else:
                    for expr in [*n.bases,*n.keywords]: visit(expr,conditional)
                return
            if isinstance(n,BARRIERS):
                unknown.append({"file":path,"line":n.lineno,"kind":"nested_expression_scope","owner":owner})
                # Walrus assignment may bind in the enclosing scope.
                if any(isinstance(x,ast.NamedExpr) for x in ast.walk(n)): scope["opaque"]=True
                return
            if isinstance(n,(ast.Global,ast.Nonlocal)):
                scope["opaque"]=True;return
            if isinstance(n,(ast.Import,ast.ImportFrom)):
                for alias in n.names:
                    if alias.name=="*":
                        scope["opaque"]=True;continue
                    if isinstance(n,ast.Import):
                        name=alias.asname or alias.name.split(".")[0]
                        module=alias.name if alias.asname else name
                        row={"kind":"import","module":module,"imported":alias.name,"symbol":None,"level":0,"line":n.lineno}
                    else:
                        name=alias.asname or alias.name
                        row={"kind":"import","module":n.module or "","symbol":alias.name,"level":n.level,"line":n.lineno}
                    bindings[name].append({**row,"conditional":conditional})
                return
            if isinstance(n,ast.Name):
                if isinstance(n.ctx,(ast.Store,ast.Del)):
                    bindings[n.id].append({"kind":"write","line":n.lineno})
                accesses.append({"owner":owner,"name":n.id,"line":n.lineno,"kind":type(n.ctx).__name__})
            if isinstance(n,ast.ExceptHandler) and n.name: bindings[n.name].append({"kind":"write","line":n.lineno})
            if isinstance(n,(ast.MatchAs,ast.MatchStar)) and n.name: bindings[n.name].append({"kind":"write","line":n.lineno})
            if isinstance(n,ast.MatchMapping) and n.rest: bindings[n.rest].append({"kind":"write","line":n.lineno})
            if isinstance(n,ast.Call):
                name=dotted(n.func)
                calls.append({"owner":owner,"name":name or "<dynamic>","line":n.lineno})
                if name in ("exec","eval","globals","locals","setattr","delattr","__import__"): scope["opaque"]=True
            branch=conditional or isinstance(n,(ast.If,ast.For,ast.AsyncFor,ast.While,ast.Try,ast.With,ast.AsyncWith,ast.Match))
            for child in ast.iter_child_nodes(n): visit(child,branch)
        for child in node.body: visit(child)
        scope["bindings"]=dict(bindings)
    visit_scope(root,path,None,"")
    # Local read/write sets are lexical dependencies, not reaching definitions.
    flow=defaultdict(lambda:{"reads":set(),"writes":set()})
    for a in accesses:
        if a["kind"]=="Load": flow[(a["owner"],a["name"])]["reads"].add(a["line"])
        else: flow[(a["owner"],a["name"])]["writes"].add(a["line"])
    return {"symbols":symbols,"scopes":scopes,"calls":calls,"unresolved":unknown,
            "accesses":[{"owner":k[0],"name":k[1],"reads":sorted(v["reads"]),"writes":sorted(v["writes"])} for k,v in sorted(flow.items())]}

def resolve(summaries,modules,files):
    symbols={k:v for s in summaries.values() for k,v in s["symbols"].items()}
    edges=[];unresolved=[]
    def module_name(path,row):
        if not row["level"]: return row["module"]
        name=files[path]["module"].split(".")
        if not path.endswith("/__init__.py") and path!="__init__.py": name=name[:-1]
        up=row["level"]-1
        if not name or up>=len(name): return None
        parts=name[:len(name)-up]
        return ".".join(parts+([row["module"]] if row["module"] else []))
    def imported(path,row):
        mod=module_name(path,row)
        if mod is None: return None,None
        targets=modules.get(mod,[])
        if len(targets)==1 and row["symbol"] is None: return targets[0],None
        # from package import module may bind a submodule.
        if row["symbol"] is not None:
            sub=modules.get(".".join(filter(None,(mod,row["symbol"]))),[])
            if len(targets)==1:
                top=summaries[targets[0]]["scopes"][targets[0]]
                b=top["bindings"].get(row["symbol"],[])
                if b: return targets[0],row["symbol"]
            if len(sub)==1: return sub[0],None
            if len(targets)==1: return targets[0],row["symbol"]
        return None,None
    def lookup(s,owner,name):
        scopes=s["scopes"]
        while owner is not None:
            local=scopes[owner]
            if local["opaque"]: return None
            b=local["bindings"].get(name)
            if b is not None:
                return b[0] if len(b)==1 and not b[0].get("conditional") else None
            parent=local["parent"]
            # Class body is not the lexical enclosing scope of methods.
            if local["kind"] in ("FunctionDef","AsyncFunctionDef") and parent is not None and scopes[parent]["kind"]=="ClassDef":
                parent=scopes[parent]["parent"]
            owner=parent
        return None
    for path,s in summaries.items():
        unresolved.extend(s["unresolved"])
        for local in s["scopes"].values():
            for rows in local["bindings"].values():
                for row in rows:
                    if row["kind"]!="import": continue
                    target,_=imported(path,row)
                    if target: edges.append({"kind":"import_candidate","from":path,"to":target,"line":row["line"]})
                    else: unresolved.append({"file":path,"kind":"import","name":row["module"],"line":row["line"]})
        for call in s["calls"]:
            parts=call["name"].split(".");binding=lookup(s,call["owner"],parts[0]);target=None
            if binding and binding["kind"]=="symbol" and len(parts)==1:
                target=binding["target"]
            elif binding and binding["kind"]=="import":
                target_file,sym=imported(path,binding)
                if target_file:
                    if sym is None and len(parts)==2: sym=parts[1]
                    elif sym is None or len(parts)!=1: sym=None
                    if sym:
                        entry=lookup(summaries[target_file],target_file,sym)
                        if entry and entry["kind"]=="symbol": target=entry["target"]
            if target:
                edges.append({"kind":"static_call_candidate","from":call["owner"],"to":target,"line":call["line"]})
            else:
                unresolved.append({"file":path,"kind":"call","owner":call["owner"],"name":call["name"],"line":call["line"]})
    return symbols,edges,unresolved
