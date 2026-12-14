"""Explicit publication of a final verified patch; never update the measured base."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

from integration.project_import import github_url, git_call
from studio.model import read_json, verified_patch

def plan(run_dir, candidate, repository, base):
    run_dir=Path(run_dir).resolve()
    url=github_url(repository)
    report=read_json(run_dir/"report.json")
    meta=read_json(run_dir/"run.json")
    if not isinstance(report,dict) or report.get("mode")!="mutation_search" or not isinstance(meta,dict):
        raise ValueError("A completed Studio mutation report and run receipt are required.")
    sha=report.get("baseline","")
    if not isinstance(sha,str) or not re.fullmatch(r"[a-f0-9]{40}",sha):
        raise ValueError("Missing pinned baseline commit.")
    if not isinstance(base,str) or not base or base.startswith("-"):
        raise ValueError("Select the measured source branch.")
    repo=Path(meta.get("repo","")).resolve()
    if not repo.is_dir(): raise ValueError("The original managed source snapshot is unavailable.")
    receipt=read_json(repo.parent/"import.json")
    if not isinstance(receipt,dict) or receipt.get("kind")!="github" or Path(receipt.get("repo","")).resolve()!=repo:
        raise ValueError("Publication requires a managed GitHub snapshot.")
    if github_url(receipt.get("source",""))!=url or receipt.get("branch")!=base or receipt.get("baseline")!=sha:
        raise ValueError("Publication destination, branch or baseline differs from the import receipt.")
    raw=next((x for x in report.get("candidates",[]) if x.get("id")==candidate),None)
    if not raw: raise ValueError("Candidate is not in the completed report.")
    if not all(raw.get(phase,{}).get("decision")=="promising" for phase in ("initial","confirmation")):
        raise ValueError("Candidate lacks independently passing initial and confirmation decisions.")
    for phase in ("initial_measurements","confirmation_measurements"):
        if raw.get(phase,{}).get("configured_tests_passed") is not True:
            raise ValueError("Candidate lacks configured correctness test evidence.")
    item={"decision":raw.get("decision"),"patch":raw.get("patch"),"raw":raw}
    patch=verified_patch(run_dir,item)
    data=patch.read_bytes()
    if hashlib.sha256(data).hexdigest()!=raw["patch_sha256"]:
        raise ValueError("Patch changed after verification.")
    return repo,url,sha,data

def create_pr(url,base,branch,title,body):
    gh=shutil.which("gh")
    if not gh: raise ValueError("Install GitHub CLI and sign in.")
    slug=url.removeprefix("https://github.com/").removesuffix(".git")
    env=dict(os.environ,GH_PROMPT_DISABLED="1",GH_HOST="github.com")
    p=subprocess.run([gh,"pr","create","--repo",slug,"--base",base,"--head",branch,
        "--title",title,"--body",body],env=env,stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90,text=True,encoding="utf-8",errors="replace")
    if p.returncode: raise RuntimeError("PR creation failed: "+p.stderr[-2048:])
    return p.stdout.strip()

def publish(run_dir,candidate,repository,base,report_path):
    repo,url,sha,data=plan(run_dir,candidate,repository,base)
    report_path=Path(report_path).resolve()
    branch="catalyst/"+uuid.uuid4().hex
    ref="refs/heads/"+branch
    result={"mode":"publication","status":"preflight","repository":url,"baseline":sha,
            "base_branch":base,"branch":branch,"candidate":candidate}
    # Reserve the receipt before any remote writes; record partial publication.
    with report_path.open("x",encoding="utf-8") as f: json.dump(result,f,indent=2)
    def save():
        tmp=report_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(result,indent=2),encoding="utf-8")
        tmp.replace(report_path)
    try:
        if not shutil.which("gh"): raise ValueError("Install GitHub CLI and sign in.")
        with tempfile.TemporaryDirectory(prefix="catalyst-publish-") as td:
            root=Path(td); work=root/"repo"; patch=root/"verified.patch"
            git_call(root,"check-ref-format","refs/heads/"+base)
            remote=git_call(root,"ls-remote","--exit-code","--heads",url,"refs/heads/"+base,github_auth=True)
            if remote.split()!=[sha,"refs/heads/"+base]:
                raise ValueError("Remote base moved; rerun the optimization against the current branch.")
            # Clone only the trusted local snapshot; Git helper is enabled only for GitHub network commands.
            git_call(root,"-c","protocol.file.allow=always","clone","--no-hardlinks","--no-recurse-submodules","--",str(repo),str(work),timeout=180)
            git_call(work,"checkout","--detach",sha)
            patch.write_bytes(data)
            git_call(work,"apply","--check","--index",str(patch))
            git_call(work,"apply","--index",str(patch))
            git_call(work,"-c","user.name=Catalyst","-c","user.email=catalyst@example.invalid",
                "-c","commit.gpgsign=false","commit","-m","Catalyst verified candidate "+candidate)
            commit=git_call(work,"rev-parse","HEAD")
            result["commit"]=commit
            result["status"]="push_attempted"; save()
            # An empty lease means the destination MUST NOT exist. Never overwrite a ref.
            git_call(work,"push","--force-with-lease="+ref+":",url,"HEAD:"+ref,timeout=180,github_auth=True)
            result["status"]="branch_created"; save()
            pr=create_pr(url,base,branch,"Catalyst optimization "+candidate,
                "Measured baseline: "+sha+"\n\nFinal reviewable candidate from Catalyst. Configured correctness and confirmation passed; this is not proof of program equivalence. Review before merging.")
            result["pull_request"]=pr
            result["status"]="pull_request_created"; save()
    except (OSError,ValueError,RuntimeError,subprocess.SubprocessError) as exc:
        result["error"]=str(exc)[-4096:]
        if result["status"]=="preflight": result["status"]="rejected"
        save()
    return result
