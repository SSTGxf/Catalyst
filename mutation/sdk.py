"""Declarative exact-line extension rules; no plugin imports or regex evaluation."""
import re
from .rules import Edit

def configure_literal(manifest):
    specs=manifest.get("literal_variants",[])
    if not isinstance(specs,list) or len(specs)>100: raise ValueError("At most 100 literal extension sites")
    if specs and "sdk_literal" not in manifest["rules"]: raise ValueError("Literal extensions require sdk_literal rule")
    seen=set()
    for spec in specs:
        if not isinstance(spec,dict) or set(spec)!={"path","line","original","alternatives"}: raise ValueError("Invalid literal extension")
        path,line=spec["path"],spec["line"]
        if path not in manifest["files"] or type(line) is not int or not 1<=line<=1000000 or (path,line) in seen: raise ValueError("Invalid literal extension site")
        seen.add((path,line))
        original=spec["original"]; alternatives=spec["alternatives"]
        if not isinstance(alternatives,dict) or not 1<=len(alternatives)<=16: raise ValueError("Invalid literal alternatives")
        for value in [original,*alternatives.values()]:
            if not isinstance(value,str) or not value or len(value)>4096 or any(c in value for c in ("\r","\n","\0")): raise ValueError("Literal variants must be single text lines")
        for key,value in alternatives.items():
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",key) or value==original: raise ValueError("Invalid literal alternative name or identical replacement")

def literal_edits(path,source,manifest):
    specs=[s for s in manifest.get("literal_variants",[]) if s["path"]==path]
    if not specs: return
    lines=source.decode("utf-8").splitlines(keepends=True)
    for spec in specs:
        index=spec["line"]-1
        if index>=len(lines) or lines[index].rstrip("\r\n")!=spec["original"]:
            raise ValueError("Literal extension does not match committed source")
        ending=lines[index][len(spec["original"]):]
        for name,value in sorted(spec["alternatives"].items()):
            yield Edit(path,"sdk_literal_"+name,index+1,index,index+1,(value+ending,))
