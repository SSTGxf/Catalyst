"""Revision-to-revision impact from pinned source graphs; candidate reachability, not proof."""
from collections import defaultdict, deque


def impact(before, after):
    for graph in (before,after):
        if not isinstance(graph,dict) or not all(isinstance(graph.get(k),dict) for k in ("files","symbols")) or not isinstance(graph.get("edges"),list):
            raise ValueError("Invalid source graph")
    old,new=before["files"],after["files"]
    changed={p for p in set(old)|set(new) if old.get(p,{}).get("blob")!=new.get(p,{}).get("blob")}
    reverse=defaultdict(set)
    for graph in (before,after):
        def file(key):
            return graph["symbols"].get(key,{}).get("file",key)
        for edge in graph["edges"]:
            a,b=file(edge["from"]),file(edge["to"])
            if a in graph["files"] and b in graph["files"]:
                reverse[b].add(a)
    distance={p:0 for p in changed}
    queue=deque(sorted(changed))
    while queue:
        target=queue.popleft()
        for dependent in sorted(reverse[target]):
            if dependent not in distance:
                distance[dependent]=distance[target]+1
                queue.append(dependent)
    return {"baseline":before.get("revision"),"candidate":after.get("revision"),
            "changed":sorted(changed),"affected":[{"file":p,"distance":d} for p,d in sorted(distance.items(),key=lambda x:(x[1],x[0]))],
            "unresolved_before":len(before.get("unresolved",[])),"unresolved_after":len(after.get("unresolved",[])),
            "limitations":["Potential reverse reachability only; unresolved calls and unsupported languages can hide impact.",
                           "Do not use to skip correctness tests."]}
