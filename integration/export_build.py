"""Rebuild and independently revalidate a reviewable candidate before exporting one artifact."""
import hashlib
import json
import os
from pathlib import Path,PurePosixPath
import re
import shutil
import tempfile
import zipfile
from .project_import import git_call
from studio.model import read_json,verified_patch

def file_hash(path):
    h=hashlib.sha256()
    with Path(path).open("rb") as f:
        for chunk in iter(lambda:f.read(1024*1024),b""): h.update(chunk)
    return h.hexdigest()

def relative_artifact(value):
    if not isinstance(value,str) or not value or "\\" in value or ":" in value or PurePosixPath(value).is_absolute() or any(p in ("",".","..",".git") for p in value.split("/")):
        raise ValueError("Artifact must be a repository-relative file")
    return value

def export_build(run_dir,candidate,artifact,destination):
    from catalyst import experiment,load_config
    from mutation.search import assess,load_manifest
    from mutation.trials import baseline_anchor,assess_trial
    from profiling.base import python_doctor,needs_python
    from toolchain import experiment_toolchain
    run_dir=Path(run_dir).resolve(); artifact=relative_artifact(artifact); destination=Path(destination).resolve()
    if destination.suffix.lower()!=".zip" or destination.exists(): raise ValueError("Choose a new ZIP file")
    report=read_json(run_dir/"report.json"); meta=read_json(run_dir/"run.json")
    if not isinstance(report,dict) or report.get("mode")!="mutation_search" or not isinstance(meta,dict):
        raise ValueError("A completed Studio mutation report is required")
    row=next((x for x in report.get("candidates",[]) if x.get("id")==candidate),None)
    if not row or row.get("decision")!="review_required" or not all(row.get(p,{}).get("decision")=="promising" for p in ("initial","confirmation")):
        raise ValueError("Candidate is not independently reviewable")
    if not all(row.get(p,{}).get("configured_tests_passed") is True for p in ("initial_measurements","confirmation_measurements")):
        raise ValueError("Missing configured test evidence")
    patch=verified_patch(run_dir,{"decision":row["decision"],"patch":row["patch"],"raw":row})
    expected_tree=row["confirmation_measurements"]["revisions"]["candidate"]["tree"]; sha=report["baseline"]
    if not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})",sha) or not re.fullmatch(r"(?:[a-f0-9]{40}|[a-f0-9]{64})",expected_tree):
        raise ValueError("Missing exact measured Git identity")
    cfg_data=row["confirmation_measurements"]["configuration"]; manifest_data=report["manifest"]
    with tempfile.TemporaryDirectory(prefix="catalyst-export-") as td:
        root=Path(td); cfg_path=root/"config.json"; manifest_path=root/"manifest.json"
        cfg_path.write_text(json.dumps(cfg_data),encoding="utf-8")
        manifest_path.write_text(json.dumps(manifest_data),encoding="utf-8")
        cfg=load_config(cfg_path); manifest=load_manifest(manifest_path)
        if not cfg["build"] or not cfg["test"] or cfg["samples"]<5: raise ValueError("Export requires a reviewed build, tests and at least five samples")
        if cfg.get("profiling",{}).get("windows"): raise ValueError("Native trace-specific export is not supported")
        tools=experiment_toolchain(cfg)
        if tools["git"]["status"]!="ok" or tools["cmake"]["status"]=="error": raise ValueError("Required toolchain unavailable")
        if needs_python(cfg):
            info=python_doctor()
            if info["status"]!="ok": raise ValueError(info["error"])
            os.environ["CATALYST_PYTHON"]=info["executable"]
        repo=Path(meta["repo"]).resolve()
        if not repo.is_dir(): raise ValueError("Original local source snapshot unavailable")
        clone=root/"repo"
        git_call(root,"-c","protocol.file.allow=always","clone","--no-hardlinks","--no-recurse-submodules","--",str(repo),str(clone),timeout=180)
        git_call(clone,"checkout","--detach",sha)
        git_call(clone,"apply","--check","--index",str(patch))
        git_call(clone,"apply","--index",str(patch))
        actual_tree=git_call(clone,"write-tree")
        if actual_tree!=expected_tree: raise ValueError("Reconstructed source tree does not match measured candidate")
        git_call(clone,"-c","user.name=Catalyst","-c","user.email=catalyst@example.invalid","-c","commit.gpgsign=false","commit","-m","Catalyst export candidate")
        candidate_sha=git_call(clone,"rev-parse","HEAD")
        git_call(clone,"update-ref","refs/heads/catalyst-export",candidate_sha)
        staged=root/"artifact"
        result={"mode":"artifact_export","status":"rejected","candidate":candidate,"baseline":sha,"candidate_tree":actual_tree,"artifact":artifact,"trials":[]}
        first=experiment(str(clone),cfg,sha,candidate_sha)
        if first.get("benchmark_status")!="completed" or first.get("configured_tests_passed") is not True:
            result["trials"].append({"assessment":{"decision":"validation_failed"},"evidence":first}); return result
        anchor=baseline_anchor(first)
        initial=assess_trial(first,manifest,anchor,assess)
        result["trials"].append({"assessment":initial,"evidence":first})
        if initial["decision"]!="promising": return result
        def capture(worktree,evidence):
            if assess_trial(evidence,manifest,anchor,assess)["decision"]!="promising": return
            path=worktree/artifact
            if not path.is_file() or path.is_symlink() or path.resolve()!=path.absolute() or not 0<path.stat().st_size<=512*1024*1024:
                raise ValueError("Built artifact missing, symlinked or larger than 512 MiB")
            # The selected output must actually be the benchmark executable.
            # Arbitrary dependency bundles and non-executable build outputs are not supported.
            argv=cfg["benchmark"]
            exe=Path(argv[0])
            if exe.is_absolute() or (worktree/exe).resolve()!=path.resolve():
                raise ValueError("Export currently requires selecting the exact relative benchmark executable")
            shutil.copyfile(path,staged)
        final=experiment(str(clone),cfg,sha,candidate_sha,artifact_callback=capture)
        confirmation=assess_trial(final,manifest,anchor,assess)
        result["trials"].append({"assessment":confirmation,"evidence":final})
        if confirmation["decision"]!="promising" or not staged.is_file(): return result
        result.update(status="revalidated_export",artifact_sha256=file_hash(staged),zip=str(destination),
                      limitation="Rebuilt artifact validated only under configured workloads; not a signed or self-contained distribution.")
        # Exclusive creation; never overwrite an existing bundle.
        with destination.open("xb") as out:
            try:
                with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_DEFLATED,compresslevel=3) as z:
                    z.write(staged,"artifact/"+PurePosixPath(artifact).name)
                    z.write(patch,"candidate.patch")
                    z.writestr("evidence.json",json.dumps(result,indent=2,allow_nan=False))
            except BaseException:
                out.close(); destination.unlink(missing_ok=True); raise
        return result
