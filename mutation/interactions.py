"""Compare confirmed pair performance against independent multiplicative effects."""
import itertools
import math

def keys(row):
    return tuple(sorted((e["path"],e["line"],e["rule"]) for e in row["changes"]))

def effect(row):
    if row.get("decision")!="review_required":
        return None
    vals=[row[t]["time_reduction_percent"] for t in ("initial","confirmation")]
    if any(not isinstance(v,(int,float)) or not math.isfinite(v) or not 0<v<100 for v in vals):
        return None
    return sorted(1-v/100 for v in vals)

def analyze_interactions(records):
    singles={keys(r)[0]:r for r in records if len(r["changes"])==1 and effect(r)}
    out=[]
    for row in records:
        k=keys(row)
        if len(k)!=2:
            continue
        base={"candidate":row["id"],"changes":row["changes"],"decision":row["decision"]}
        if not all(x in singles for x in k) or not effect(row):
            out.append({**base,"classification":"insufficient_confirmed_evidence"})
            continue
        a,b=(effect(singles[x]) for x in k)
        observed=effect(row)
        expected=[a[0]*b[0],a[1]*b[1]]
        # Range over both independently observed trials. Not confidence bounds.
        ratio=[observed[0]/expected[1],observed[1]/expected[0]]
        classification=("synergy" if ratio[1]<.95 else "antagonism" if ratio[0]>1.05 else "inconclusive")
        out.append({**base,"classification":classification,
                    "component_candidates":[singles[x]["id"] for x in k],
                    "expected_time_ratio_range":expected,"observed_time_ratio_range":observed,
                    "interaction_ratio_range":ratio,
                    "better_than_best_single_conservative":observed[1]<min(a[1],b[1])})
    return {"pairs":out,"limitations":["Multiplicative independence is a heuristic, not a causal model.",
             "Separate trials may have different baseline conditions; ranges are not confidence intervals.",
             "Only independently confirmed pairs and singles receive interaction classifications."]}

def pair_credit(records):
    result={}
    for row in analyze_interactions(records)["pairs"]:
        if row["classification"] in ("synergy","antagonism"):
            k=tuple(sorted((e["path"],e["line"],e["rule"]) for e in row["changes"]))
            lo,hi=row["interaction_ratio_range"]
            # conservative effect; only used to prioritize, never accept.
            result[k]=max(-.5,min(.5,-math.log(hi if hi<1 else lo)))
    return result
