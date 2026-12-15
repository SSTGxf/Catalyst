"""Explicitly approved, sanitized evidence summary publication to private GitHub repositories."""
import base64
import hashlib
import json
import math
import re
from pathlib import Path

from .github_native import api

SHA=re.compile(r"[0-9a-f]{40}")
REPO=re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9_.-]+")
METRICS={"displayed_fps","generated_displayed_fps","dropped_fraction","display_p95_ms","game_displayed_fps"}
STATES={"passed","failed","unverified"}
RESULTS={"review_required","failed","blocked","unverified"}


def summary(report):
    # Never send source, commands, raw logs, paths, host names, tokens or process lists.
    if not isinstance(report,dict) or report.get("status") not in RESULTS:
        raise ValueError("Expected a physical build-comparison report")
    out={"schema":1,"status":report["status"],"revisions":{},"phases":[],
         "qualification":"Display metric evidence only; not release approval"}
    for label in ("baseline","candidate"):
        r=report.get("revisions",{}).get(label,{})
        if r:
            sha=r.get("commit","");digest=r.get("sha256","")
            if not isinstance(sha,str) or not SHA.fullmatch(sha) or not isinstance(digest,str) or not re.fullmatch(r"[0-9a-f]{64}",digest):
                raise ValueError("Invalid revision identity")
            out["revisions"][label]={"commit":sha,"executable_sha256":digest}
    for phase in report.get("comparison",{}).get("phases",[]):
        if phase.get("name") not in ("initial","confirmation") or phase.get("status") not in STATES:
            raise ValueError("Invalid phase")
        checks=[]
        for c in phase.get("checks",[]):
            if c.get("metric") not in METRICS or c.get("status") not in STATES:
                raise ValueError("Invalid metric")
            row={k:c[k] for k in ("metric","status","baseline","candidate")}
            if any(type(row[k]) not in (int,float) or not math.isfinite(row[k]) or row[k]<0 for k in ("baseline","candidate")):
                raise ValueError("Invalid measured value")
            checks.append(row)
        out["phases"].append({"name":phase["name"],"status":phase["status"],"checks":checks})
    return out


def payload(report_path,repository):
    if not isinstance(repository,str) or not REPO.fullmatch(repository) or repository.split("/")[1] in (".",".."):
        raise ValueError("Expected explicit owner/private-repository")
    p=Path(report_path)
    if p.stat().st_size>32*1024*1024: raise ValueError("Report too large")
    raw=p.read_bytes()
    value=summary(json.loads(raw))
    value["source_report_sha256"]=hashlib.sha256(raw).hexdigest()
    body=json.dumps(value,sort_keys=True,indent=2,allow_nan=False).encode()+b"\n"
    digest=hashlib.sha256(repository.encode()+b"\0"+body).hexdigest()
    return body,digest


def publish(report_path,repository,approved):
    body,digest=payload(report_path,repository)
    if digest!=approved: raise ValueError("Publication approval mismatch")
    info=api("/repos/"+repository)
    if info.get("private") is not True or info.get("full_name","").casefold()!=repository.casefold():
        raise ValueError("Evidence publication requires an explicitly selected private repository")
    path="catalyst-evidence/"+digest+".json"
    result=api("/repos/"+repository+"/contents/"+path,"PUT",
               {"message":"Catalyst physical evidence "+digest[:12],"content":base64.b64encode(body).decode("ascii")})
    return {"status":"published","repository":repository,"path":path,"digest":digest,
            "commit":result.get("commit",{}).get("sha")}
