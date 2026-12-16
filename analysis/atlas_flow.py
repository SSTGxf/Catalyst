"""Conservative CFG, dominance and pointer-origin analysis over imported LLVM IR."""
from collections import defaultdict,deque

MAX_BLOCKS=1024
MAX_LOOPS=256
MAX_RELATIONS=100000

def analyze(function):
    blocks=function["blocks"]
    if not blocks or len(blocks)>MAX_BLOCKS:
        return {"status":"unverified","reason":"Missing or oversized CFG"}
    if any(e["from"] not in blocks or e["to"] not in blocks for e in function["edges"]) or any(b["terminator"] is None for b in blocks.values()):
        return {"status":"unverified","reason":"Incomplete CFG"}
    entry=next(iter(blocks));succ=defaultdict(set);pred=defaultdict(set)
    for e in function["edges"]:
        succ[e["from"]].add(e["to"]);pred[e["to"]].add(e["from"])
    reachable={entry};q=deque([entry])
    while q:
        for b in succ[q.popleft()]:
            if b not in reachable: reachable.add(b);q.append(b)
    # Use bitsets to bound dominance fixed-point memory and cost.
    order=sorted(reachable);bit={v:1<<i for i,v in enumerate(order)}
    all_bits=(1<<len(order))-1
    dom={v:(bit[v] if v==entry else all_bits) for v in order}
    for _ in range(len(order)+1):
        changed=False
        for v in order:
            if v==entry: continue
            intersection=all_bits
            for p in pred[v]&reachable: intersection&=dom[p]
            update=intersection|bit[v]
            if dom[v]!=update: dom[v]=update;changed=True
        if not changed: break
    else: return {"status":"unverified","reason":"Dominance convergence budget"}
    immediate={}
    for v in order:
        strict=dom[v]&~bit[v]
        # The closest strict dominator has the largest dominator set.
        options=[p for p in order if strict&bit[p]]
        immediate[v]=max(options,key=lambda p:dom[p].bit_count()) if options else None
    loops=[]
    for a in order:
        for h in sorted(succ[a]):
            if h not in reachable or not (dom[a]&bit[h]): continue
            if len(loops)>=MAX_LOOPS: return {"status":"partial","reason":"Loop budget","immediate_dominators":immediate}
            members={h,a};stack=[a] if a!=h else []
            while stack:
                p=stack.pop()
                for v in pred[p]&reachable:
                    if v not in members and dom[v]&bit[h]:
                        members.add(v);stack.append(v)
            loops.append({"header":h,"latch":a,"blocks":sorted(members),
                          "exits":sorted({z for v in members for z in succ[v] if z not in members})})
    # Track possible pointer origins through exact SSA derivations. Unknown
    # provenance remains unknown: a loaded pointer is not the slot it came from.
    origins={}
    instructions={}
    for b in blocks.values():
        for ins in b["instructions"]:
            if ins.get("result"): instructions[ins["result"]]=ins
    for arg in function.get("pointer_arguments",[]): origins[arg]={"arg:"+arg}
    for v,ins in instructions.items():
        if ins["opcode"]=="alloca": origins[v]={"stack:"+v}
    derivations={"getelementptr","bitcast","addrspacecast","phi","select"}
    for _ in range(min(len(instructions)+1,128)):
        changed=False
        for v,ins in instructions.items():
            if ins["opcode"] not in derivations: continue
            inputs=ins.get("pointer_inputs",[])
            if not inputs or any(x not in origins for x in inputs): continue
            union=set().union(*(origins[x] for x in inputs))
            if len(union)>64: continue
            if origins.get(v)!=union: origins[v]=union;changed=True
        if not changed: break
    accesses=[];groups=defaultdict(list)
    for m in function["memory"]:
        ptr=m.get("pointer");roots=sorted(origins.get(ptr,())) if ptr else []
        item={**m,"possible_origins":roots,"origin_status":"candidate" if roots else "unknown"}
        accesses.append(item)
        for origin in roots: groups[origin].append({"line":m["line"],"kind":m["kind"],"block":m["block"]})
    # Unknown aliasing is not independence. Shared origins are possible
    # dependencies, not exact byte ranges or memory reaching definitions.
    return {"status":"analyzed_cfg","entry":entry,"reachable":order,
            "unreachable":sorted(set(blocks)-reachable),"immediate_dominators":immediate,"natural_loops":loops,
            "pointer_origins":{v:sorted(x) for v,x in origins.items()},"memory_accesses":accesses,
            "memory_groups":dict(groups),"unknown_memory_origins":sum(not a["possible_origins"] for a in accesses if a["kind"] in ("load","store","atomicrmw","cmpxchg")),
            "limitations":["Dominance and natural loops describe parsed CFG only; irreducible loops are not enumerated.",
                           "Pointer origin candidates are not no-alias proofs or byte-range dependence analysis.",
                           "No lifetime, thread ordering or synchronization-removal proof."]}
