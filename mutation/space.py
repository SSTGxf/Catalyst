"""Explicit marked parameter spaces, reproducible sampling and adaptive scheduling."""
import math
import random
from itertools import combinations, product
from .composition import Candidate, compatible, MAX_EDITS
from .rules import generate_edits
from .measurement import configure_measurement
from .interactions import pair_credit
from .objectives import conservative_vector, utility

STRATEGIES=("exhaustive","random","adaptive")
MAX_POOL=4096
MAX_ATTEMPTS=100000

def edit_key(edit):
    return (edit.path,edit.line,edit.rule)

def site_key(edit):
    return f"{edit.path}:{edit.line}"

def configure_search(manifest):
    from .sdk import configure_literal
    configure_literal(manifest)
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
    priorities=manifest.setdefault("site_priorities",{})
    if not isinstance(priorities,dict) or len(priorities)>MAX_EDITS or any(
        not isinstance(k,str) or ":" not in k or type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=1
        for k,v in priorities.items()):
        raise ValueError("site_priorities must map marked sites to scores in [0,1]")
    if type(manifest.setdefault("progressive_depth",False)) is not bool:
        raise ValueError("progressive_depth must be boolean")
    if type(manifest.setdefault("parent_confirmation",False)) is not bool:
        raise ValueError("parent_confirmation must be boolean")
    cache=manifest.get("cache_target_bytes")
    if cache is not None and (type(cache) is not int or not 1<=cache<=2**40):
        raise ValueError("Invalid cache_target_bytes")
    if type(manifest.setdefault("profile_initial",False)) is not bool: raise ValueError("profile_initial must be boolean")
    if type(manifest.setdefault("reprofile_confirmed",False)) is not bool:
        raise ValueError("reprofile_confirmed must be boolean")
    if type(manifest.setdefault("iterative_refinement",False)) is not bool:
        raise ValueError("iterative_refinement must be boolean")
    if manifest["iterative_refinement"] and strategy!="adaptive":
        raise ValueError("iterative_refinement requires adaptive search")
    finalists=manifest.setdefault("finalists",0)
    if type(finalists) is not int or not 0<=finalists<=5:
        raise ValueError("finalists must be 0–5")
    if type(manifest.setdefault("consolidate",False)) is not bool:
        raise ValueError("consolidate must be boolean")
    if "max_baseline_drift_percent" in manifest:
        drift=manifest["max_baseline_drift_percent"]
        if type(drift) not in (int,float) or not math.isfinite(drift) or not 0<=drift<=100:
            raise ValueError("Invalid max_baseline_drift_percent")
    retries=manifest.setdefault("baseline_retries",0)
    if type(retries) is not int or not 0<=retries<=2:
        raise ValueError("baseline_retries must be 0–2")
    configure_measurement(manifest)
    measurement_retries=manifest.setdefault("measurement_retries",0)
    if type(measurement_retries) is not int or not 0<=measurement_retries<=2:
        raise ValueError("measurement_retries must be 0–2")
    return manifest

class ParameterSpace:
    def __init__(self,sources,manifest):
        self.manifest=configure_search(manifest)
        groups={}
        count=0
        from itertools import chain
        from .sdk import literal_edits
        for path,source in sources.items():
            for edit in chain(generate_edits(path,source,manifest["rules"]),literal_edits(path,source,manifest)):
                if edit.rule.startswith(("glsl_lds_padding_","python_auto_","cmake_auto_native_","cpp_auto_unsigned_pow2_","cpp_auto_unsigned_mul_pow2_","cmake_auto_shader_")) and edit.rule not in manifest["domains"].get(site_key(edit),[]):
                    continue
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
        if set(manifest["site_priorities"])-set(groups):
            raise ValueError("Unknown marked site in site_priorities")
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
        self.prior_rewards={}
        self.prior_candidates={}
        self.confirmed_candidates={}
        self.confirmed_ids={}
        self.visited=set()
        self.refinement_parents={}
        self.refinement_count=0
        self.dynamic_priorities={}

    def next(self):
        if not self.pending or len(self.history)>=self.cfg["max_candidates"]:
            return None
        reason=self.strategy
        score=None
        if self.strategy=="adaptive":
            eligible=list(range(len(self.pending)))
            if self.cfg["progressive_depth"]:
                depth_limit=min(self.space.depth,1+len(self.history)//2)
                shallow=[i for i in eligible if len(self.pending[i].edits)<=depth_limit]
                if shallow:
                    eligible=shallow
            def hotspot(c):
                from profiling.cpu_cache import priority
                return sum(self.dynamic_priorities.get(site_key(e),self.cfg["site_priorities"].get(site_key(e),0))+
                           .25*priority(e.rule,self.cfg.get("cache_target_bytes")) for e in c.edits)/len(c.edits)
            # Begin with a singleton where available. Every third trial is a
            # forced exploration; never let an unmeasured combination inherit a pass.
            singles=[i for i in eligible if len(self.pending[i].edits)==1]
            if not self.history and singles and not self.prior_rewards:
                index=max(singles,key=lambda i:hotspot(self.pending[i]))
                reason="initial_single"
            elif len(self.history)%3==2 or not (self.rewards or self.prior_rewards):
                index=self.rng.choice(eligible)
                reason="exploration"
            else:
                def priority(c):
                    keys=[edit_key(e) for e in c.edits]
                    known=[self.rewards.get(k,self.prior_rewards.get(k,0)) for k in keys]
                    novelty=sum(k not in self.observations for k in keys)/len(keys)
                    pair_score=sum(self.pair_rewards.get(tuple(sorted(pair)),0) for pair in combinations(keys,2))
                    historical=self.prior_candidates.get(tuple(sorted(keys)),0)
                    # Credit a confirmed subset of a deeper candidate, without treating it as measured.
                    subset=max((v for k,v in self.confirmed_candidates.items() if len(k)<len(keys) and set(k)<=set(keys)),default=0)
                    return sum(known)/len(keys)+.05*novelty-.1*sum(k in self.rejected for k in keys)/len(keys)+pair_score/max(1,len(keys)-1)+.15*historical+.15*subset+.10*hotspot(c)
                index=max(eligible,key=lambda i:priority(self.pending[i]))
                score=priority(self.pending[index])
                reason="evidence_priority"
        else:
            index=0
        candidate=self.pending.pop(index)
        key=tuple(sorted(edit_key(e) for e in candidate.edits))
        self.visited.add(key)
        event={"selection":reason,"priority":score,"remaining_pool":len(self.pending)}
        if key in self.refinement_parents:
            event["refinement_parent"]=self.refinement_parents[key]
        if self.cfg["parent_confirmation"]:
            parents=[p for p in self.confirmed_ids if len(p)<len(key) and set(p)<=set(key)]
            if parents:
                best=max(parents,key=lambda p:(self.confirmed_candidates[p],len(p),p))
                event["refinement_parent"]=self.confirmed_ids[best]
        self.history.append(event)
        return candidate,event

    def reward(self,row):
        vector=conservative_vector(row,self.cfg)
        if not 0<vector["primary"]<100 or not all(math.isfinite(v) for v in vector.values()):
            return 0
        if self.cfg.get("objectives"):
            return max(0,min(2,utility(vector,self.cfg)/100))
        return -math.log1p(-vector["primary"]/100)

    def seed_history(self,candidate,row):
        if row.get("decision")!="review_required":
            return
        try:
            reward=self.reward(row)*.5
        except (KeyError,TypeError,ValueError,OverflowError):
            return
        keys=tuple(sorted(edit_key(e) for e in candidate.edits))
        if reward>0:
            self.prior_candidates[keys]=reward
            for key in keys:
                self.prior_rewards[key]=max(reward/len(keys),self.prior_rewards.get(key,0))

    def expand_confirmed(self,candidate,row):
        """Extend a confirmed configuration by one reviewed compatible site."""
        if not self.cfg["iterative_refinement"] or len(candidate.edits)>=self.space.depth:
            return
        known=self.visited|{tuple(sorted(edit_key(e) for e in c.edits)) for c in self.pending}
        remaining=min(16,self.cfg["pool_size"]-len(self.pending),
                      self.cfg["pool_size"]-self.refinement_count)
        if remaining<=0: return
        parent=row.get("id","confirmed")
        options=[]
        for group in self.space.groups:
            for edit in group:
                edits=tuple(sorted((*candidate.edits,edit),key=edit_key))
                key=tuple(edit_key(e) for e in edits)
                if key in known or not self.space.allowed(edits):
                    continue
                options.append((key,Candidate(edits)))
        # Deterministic ordering favors reviewed profiled hotspots.
        options.sort(key=lambda item:(-max(self.dynamic_priorities.get(site_key(e),self.cfg["site_priorities"].get(site_key(e),0)) for e in item[1].edits),item[0]))
        for key,new in options[:remaining]:
            self.pending.append(new)
            self.refinement_parents[key]=parent
            self.refinement_count+=1

    def observe(self,candidate,row):
        keys=[edit_key(e) for e in candidate.edits]
        if "changes" in row and "id" in row:
            self.completed.append(row)
            self.pair_rewards=pair_credit(self.completed)
        for key in keys:
            self.observations[key]=self.observations.get(key,0)+1
        if row["decision"]=="review_required":
            reward=self.reward(row)
            # Only current independently confirmed observations receive full credit.
            self.confirmed_candidates[tuple(sorted(keys))]=reward
            if row.get("id"): self.confirmed_ids[tuple(sorted(keys))]=row["id"]
            if reward>0:
                for key in keys:
                    self.rewards[key]=max(reward/len(keys),self.rewards.get(key,0))
                self.expand_confirmed(candidate,row)
        elif len(keys)==1 and row["decision"] in ("validation_failed","gpu_correctness_failed","gpu_regression","secondary_objective_failed"):
            self.rejected.add(keys[0])
