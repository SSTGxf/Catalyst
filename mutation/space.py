"""Explicit marked parameter spaces, reproducible sampling and adaptive scheduling."""
import math
import random
from itertools import combinations, product
from .composition import Candidate, compatible, MAX_EDITS
from .rules import generate_edits
from .interactions import pair_credit

STRATEGIES=("exhaustive","random","adaptive")
MAX_POOL=4096
MAX_ATTEMPTS=100000

def edit_key(edit):
    return (edit.path,edit.line,edit.rule)

def site_key(edit):
    return f"{edit.path}:{edit.line}"

def configure_search(manifest):
    strategy=manifest.setdefault("strategy","exhaustive")
    if strategy not in STRATEGIES:
        raise ValueError("Unknown search strategy")
    seed=manifest.setdefault("seed",42)
    if type(seed) is not int or not 0<=seed<2**32:
        raise ValueError("seed must be an unsigned 32-bit integer")
    pool=manifest.setdefault("pool_size",max(128,manifest.get("max_candidates",12)*8))
    if type(pool) is not int or not manifest.get("max_candidates",12)<=pool<=MAX_POOL:
        raise ValueError("pool_size must be >= max_candidates and <= 4096")
    domains=manifest.setdefault("domains",{})
    if not isinstance(domains,dict) or len(domains)>MAX_EDITS:
        raise ValueError("domains must map marked path:line sites to allowed rule identifiers")
    for site,choices in domains.items():
        if not isinstance(site,str) or ":" not in site or not isinstance(choices,list) or any(
            not isinstance(c,str) or not c for c in choices) or len(set(choices))!=len(choices):
            raise ValueError("Invalid parameter domain")
    exclusions=manifest.setdefault("exclude_combinations",[])
    if not isinstance(exclusions,list) or len(exclusions)>256:
        raise ValueError("Invalid exclusion list")
    for constraint in exclusions:
        if not isinstance(constraint,dict) or not 2<=len(constraint)<=4 or any(
            not isinstance(k,str) or not isinstance(v,str) for k,v in constraint.items()):
            raise ValueError("Exclusion must map 2–4 marked sites to rule identifiers")
    retries=manifest.setdefault("baseline_retries",0)
    if type(retries) is not int or not 0<=retries<=2:
        raise ValueError("baseline_retries must be 0–2")
    return manifest

class ParameterSpace:
    def __init__(self,sources,manifest):
        self.manifest=configure_search(manifest)
        groups={}
        count=0
        for path,source in sources.items():
            for edit in generate_edits(path,source,manifest["rules"]):
                count+=1
                if count>MAX_EDITS:
                    raise ValueError("Parameter space exceeds 1024 available edits")
                key=site_key(edit)
                groups.setdefault(key,[]).append(edit)
        for key,choices in manifest["domains"].items():
            if key not in groups or not set(choices)<=set(e.rule for e in groups[key]):
                raise ValueError("Unknown site or variant in domain: "+key)
            groups[key]=[e for e in groups[key] if e.rule in choices]
        for constraint in manifest["exclude_combinations"]:
            for key,value in constraint.items():
                if key not in groups or value not in {e.rule for e in groups[key]}:
                    raise ValueError("Unknown site or variant in exclusion: "+key)
        self.groups=[g for g in groups.values() if g]
        self.depth=min(manifest.get("max_changes",1),len(self.groups))
        self.exclusions=[set(c.items()) for c in manifest["exclude_combinations"]]
        # Coefficients of product(1 + number_of_alternatives*x), truncated to depth.
        counts=[1]+[0]*self.depth
        for group in self.groups:
            for d in range(self.depth,0,-1):
                counts[d]+=counts[d-1]*len(group)
        self.counts=counts
        self.upper_bound=sum(counts[1:])

    def allowed(self,edits):
        if not compatible(edits):
            return False
        selected={(site_key(e),e.rule) for e in edits}
        return not any(c<=selected for c in self.exclusions)

    def describe(self):
        return {"sites":[{"site":site_key(g[0]),"alternatives":[e.rule for e in g],
                          "baseline_implicit":True} for g in self.groups],
                "unconstrained_count_by_depth":self.counts[1:],
                "unconstrained_upper_bound":self.upper_bound,
                "exclusions":self.manifest["exclude_combinations"]}

    def exhaustive(self,limit):
        emitted=examined=0
        for depth in range(1,self.depth+1):
            for selected in combinations(self.groups,depth):
                if not compatible([g[0] for g in selected]):
                    examined+=1
                    if examined>MAX_ATTEMPTS:
                        raise ValueError("Parameter planning limit exceeded")
                    continue
                for edits in product(*selected):
                    examined+=1
                    if examined>MAX_ATTEMPTS:
                        raise ValueError("Parameter planning limit exceeded")
                    if self.allowed(edits):
                        yield Candidate(edits)
                        emitted+=1
                        if emitted>=limit:
                            return

    def pool(self,limit,rng):
        if self.upper_bound<=MAX_POOL:
            result=list(self.exhaustive(MAX_POOL))
            rng.shuffle(result)
            return result[:limit]
        # Stratified by combination depth, not uniform over all possible configurations.
        result=[]
        seen=set()
        attempts=0
        active=list(range(1,self.depth+1))
        by_depth={d:0 for d in active}
        while len(result)<limit and active and attempts<MAX_ATTEMPTS:
            d=active[attempts%len(active)]
            attempts+=1
            indexes=sorted(rng.sample(range(len(self.groups)),d))
            edits=tuple(rng.choice(self.groups[i]) for i in indexes)
            key=tuple(edit_key(e) for e in edits)
            if key not in seen and self.allowed(edits):
                seen.add(key)
                result.append(Candidate(edits))
                by_depth[d]+=1
                if by_depth[d]>=self.counts[d]:
                    active.remove(d)
        return result

class Scheduler:
    """Adaptive heuristic: confirmed component evidence + seeded exploration.

    No candidate bypasses independent validation. Scores are priorities, not
    predictions or statistical evidence; rejected/noisy timings cannot earn credit.
    """
    def __init__(self,space):
        self.space=space
        self.cfg=space.manifest
        self.rng=random.Random(self.cfg["seed"])
        self.strategy=self.cfg["strategy"]
        cap=self.cfg["max_candidates"]
        if self.strategy=="exhaustive":
            self.pending=list(space.exhaustive(cap))
        else:
            self.pending=space.pool(cap if self.strategy=="random" else self.cfg["pool_size"],self.rng)
        self.pool_count=len(self.pending)
        self.history=[]
        self.rewards={}
        self.observations={}
        self.rejected=set()
        self.completed=[]
        self.pair_rewards={}

    def next(self):
        if not self.pending or len(self.history)>=self.cfg["max_candidates"]:
            return None
        reason=self.strategy
        score=None
        if self.strategy=="adaptive":
            # Begin with a singleton where available. Every third trial is a
            # forced exploration; never let an unmeasured combination inherit a pass.
            singles=[i for i,c in enumerate(self.pending) if len(c.edits)==1]
            if not self.history and singles:
                index=singles[0]
                reason="initial_single"
            elif len(self.history)%3==2 or not self.rewards:
                index=self.rng.randrange(len(self.pending))
                reason="exploration"
            else:
                def priority(c):
                    keys=[edit_key(e) for e in c.edits]
                    known=[self.rewards[k] for k in keys if k in self.rewards]
                    novelty=sum(k not in self.observations for k in keys)/len(keys)
                    pair_score=sum(self.pair_rewards.get(tuple(sorted(pair)),0) for pair in combinations(keys,2))
                    return sum(known)/len(keys)+.05*novelty-.1*sum(k in self.rejected for k in keys)/len(keys)+pair_score/max(1,len(keys)-1)
                index=max(range(len(self.pending)),key=lambda i:priority(self.pending[i]))
                score=priority(self.pending[index])
                reason="evidence_priority"
        else:
            index=0
        candidate=self.pending.pop(index)
        event={"selection":reason,"priority":score,"remaining_pool":len(self.pending)}
        self.history.append(event)
        return candidate,event

    def observe(self,candidate,row):
        keys=[edit_key(e) for e in candidate.edits]
        if "changes" in row and "id" in row:
            self.completed.append(row)
            self.pair_rewards=pair_credit(self.completed)
        for key in keys:
            self.observations[key]=self.observations.get(key,0)+1
        if row["decision"]=="review_required":
            reduction=min(row["initial"]["time_reduction_percent"],row["confirmation"]["time_reduction_percent"])
            # Divide credit among components; combination evidence is not an
            # independent estimate of a component's causal contribution.
            if 0<reduction<100 and math.isfinite(reduction):
                reward=-math.log1p(-reduction/100)/len(keys)
                for key in keys:
                    self.rewards[key]=max(reward,self.rewards.get(key,0))
        elif len(keys)==1 and row["decision"] in ("validation_failed","gpu_correctness_failed","gpu_regression"):
            self.rejected.add(keys[0])
