"""Compare program output while ignoring only numbers proven volatile on the baseline.

The volatile positions are learned from baseline runs alone and frozen before any
candidate exists, so a candidate can never influence what is ignored.
"""
import re

TOKEN=re.compile(r"[0-9]+(?:\.[0-9]+)*(?:[eE][-+]?[0-9]+)?|[^0-9]+")
MAX_TEXT=1024*1024
MAX_VOLATILE=4096


def number(token):
    return token[0] in "0123456789"


def tokens(data):
    if len(data)>MAX_TEXT: raise ValueError("Masked text output exceeds 1 MiB")
    text=data.decode("utf-8")
    result=TOKEN.findall(text)
    # Column padding shifts with number width; only the amount of blank space is normalized.
    return [t if number(t) else re.sub(r"[ \t]+"," ",t) for t in result]


def learn(outputs):
    """Return volatile token indexes, or None when the variation is not purely numeric."""
    rows=[tokens(o) for o in outputs]
    if len(rows)<3 or len({len(r) for r in rows})!=1: return None
    volatile=[]
    for i,column in enumerate(zip(*rows)):
        if len(set(column))==1: continue
        if not all(number(t) for t in column): return None
        volatile.append(i)
    return volatile if len(volatile)<=MAX_VOLATILE else None


def stable_numbers(data,volatile):
    skip=set(volatile)
    return sum(number(t) and i not in skip for i,t in enumerate(tokens(data)))


def configure_masked(case):
    v=case.get("volatile")
    if not isinstance(v,list) or not 1<=len(v)<=MAX_VOLATILE or any(type(i) is not int or i<0 for i in v) or v!=sorted(set(v)):
        raise ValueError("masked_text requires sorted unique volatile token indexes")


def masked_text(baseline,candidate,case):
    a,b=tokens(baseline),tokens(candidate)
    skip=set(case["volatile"])
    if skip and max(skip)>=len(a): raise ValueError("Volatile index outside baseline output")
    if not stable_numbers(baseline,skip): raise ValueError("Masked output has no stable numeric evidence")
    if len(a)!=len(b):
        return {"passed":False,"reason":"output structure changed","baseline_tokens":len(a),"candidate_tokens":len(b)}
    bad=[i for i,(x,y) in enumerate(zip(a,b))
         if (not (number(x) and number(y)) if i in skip else x!=y)]
    return {"passed":not bad,"compared_tokens":len(a)-len(skip),"ignored_tokens":len(skip),"mismatches":len(bad),
            "first_mismatch":bad[0] if bad else None}
