"""Plan and evaluate a first-parent regression interval using measured classifications."""
from integration.discovery import read_git


def history(repo, good, bad, limit=256):
    if type(limit) is not int or not 2<=limit<=1024:
        raise ValueError("Invalid history budget")
    def pin(ref):
        return read_git(repo,"rev-parse","--verify","--end-of-options",ref+"^{commit}",limit=128).decode().strip()
    good,bad=pin(good),pin(bad)
    if good==bad: raise ValueError("Endpoints are identical")
    raw=read_git(repo,"rev-list","--first-parent",f"--max-count={limit}",bad,limit=128*limit).decode().splitlines()
    if good not in raw:
        raise ValueError("Good revision not within bounded first-parent history of bad revision")
    return list(reversed(raw[:raw.index(good)+1]))


def next_experiment(revisions, classifications):
    """No monotonicity assumption for certification; binary probe is only a heuristic."""
    if len(revisions)<2 or len(set(revisions))!=len(revisions) or set(classifications)-set(revisions):
        raise ValueError("Invalid revision interval")
    if any(v not in ("good","bad","unverified") for v in classifications.values()):
        raise ValueError("Invalid measured classification")
    for endpoint,expected in ((revisions[0],"good"),(revisions[-1],"bad")):
        actual=classifications.get(endpoint)
        if actual is None: return {"status":"measure","revision":endpoint,"reason":"Reproduce endpoint"}
        if actual!=expected: return {"status":"blocked","reason":"Endpoint not reproduced","revision":endpoint}
    measured=[(i,classifications.get(r)) for i,r in enumerate(revisions)]
    # Enumerate any verified good-to-bad boundaries without attributing causality.
    transitions=[{"last_good":revisions[i],"first_bad":revisions[i+1]}
                 for i in range(len(revisions)-1)
                 if measured[i][1]=="good" and measured[i+1][1]=="bad"]
    missing=[i for i,v in measured if v is None]
    if missing:
        anchors=[i for i,v in measured if v in ("good","bad")]
        def score(i): return min(abs(i-j) for j in anchors)
        idx=max(missing,key=score)
        return {"status":"measure","revision":revisions[idx],"observed_transitions":transitions,
                "reason":"Probe unmeasured history; do not assume one monotonic regression"}
    unknown=[revisions[i] for i,v in measured if v=="unverified"]
    if unknown: return {"status":"unverified","unknown":unknown,"observed_transitions":transitions}
    return {"status":"classified","observed_transitions":transitions,
            "limitations":["First-parent transitions only, not proof of the responsible code or merge-parent history."]}
