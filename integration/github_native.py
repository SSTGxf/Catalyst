"""Native GitHub API and Windows Credential Manager; no gh, token files or client secret."""
import base64
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import re
import sys
import time
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError, URLError

TARGET="Catalyst/GitHub"
API="https://api.github.com"
AUTH="https://github.com/login"
MAX_RESPONSE=8*1024*1024

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs): return None

class Credential(ctypes.Structure):
    _fields_=[("Flags",wintypes.DWORD),("Type",wintypes.DWORD),("TargetName",wintypes.LPWSTR),
        ("Comment",wintypes.LPWSTR),("LastWritten",wintypes.FILETIME),("CredentialBlobSize",wintypes.DWORD),
        ("CredentialBlob",ctypes.POINTER(ctypes.c_ubyte)),("Persist",wintypes.DWORD),
        ("AttributeCount",wintypes.DWORD),("Attributes",ctypes.c_void_p),
        ("TargetAlias",wintypes.LPWSTR),("UserName",wintypes.LPWSTR)]

def _vault():
    if os.name!="nt": raise RuntimeError("Persistent native GitHub login currently requires Windows Credential Manager.")
    lib=ctypes.WinDLL("Advapi32",use_last_error=True)
    lib.CredReadW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,ctypes.POINTER(ctypes.POINTER(Credential))]
    lib.CredReadW.restype=wintypes.BOOL
    lib.CredWriteW.argtypes=[ctypes.POINTER(Credential),wintypes.DWORD]; lib.CredWriteW.restype=wintypes.BOOL
    lib.CredDeleteW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD]; lib.CredDeleteW.restype=wintypes.BOOL
    lib.CredFree.argtypes=[ctypes.c_void_p]; lib.CredFree.restype=None
    return lib

def stored():
    if os.name!="nt": return {}
    lib=_vault(); ptr=ctypes.POINTER(Credential)()
    if not lib.CredReadW(TARGET,1,0,ctypes.byref(ptr)):
        if ctypes.get_last_error()==1168: return {}
        raise RuntimeError("Cannot read Windows credentials.")
    try:
        raw=ctypes.string_at(ptr.contents.CredentialBlob,ptr.contents.CredentialBlobSize)
        value=json.loads(raw.decode("utf-8"))
        return value if isinstance(value,dict) else {}
    finally: lib.CredFree(ptr)

def account_name():
    try: return str(stored().get("login",""))
    except (OSError,ValueError,RuntimeError): return ""

def token():
    value=stored().get("token")
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_]+",value):
        raise ValueError("Sign in to GitHub in Catalyst first.")
    return value

def remember(value,login):
    if not isinstance(value,str) or not re.fullmatch(r"[A-Za-z0-9_]+",value): raise ValueError("Invalid GitHub token format.")
    raw=json.dumps({"token":value,"login":login}).encode()
    if len(raw)>2560: raise ValueError("Credential exceeds Windows storage limit.")
    lib=_vault(); blob=(ctypes.c_ubyte*len(raw)).from_buffer_copy(raw)
    cred=Credential(); cred.Type=1; cred.TargetName=TARGET; cred.UserName=login
    cred.CredentialBlobSize=len(raw); cred.CredentialBlob=blob; cred.Persist=2
    if not lib.CredWriteW(ctypes.byref(cred),0): raise RuntimeError("Windows Credential Manager could not save the login.")

def logout():
    lib=_vault()
    if not lib.CredDeleteW(TARGET,1,0) and ctypes.get_last_error()!=1168:
        raise RuntimeError("Windows Credential Manager could not delete the login.")

def request(url,method="GET",data=None,access=None,form=False):
    parsed=urlsplit(url)
    if parsed.scheme!="https" or parsed.netloc not in ("github.com","api.github.com"):
        raise ValueError("Unexpected GitHub endpoint.")
    if access and parsed.netloc!="api.github.com": raise ValueError("Refusing to send API credentials to another host.")
    headers={"Accept":"application/json" if form else "application/vnd.github+json","User-Agent":"Catalyst-Studio"}
    payload=None
    if access: headers["Authorization"]="Bearer "+access
    if data is not None:
        headers["Content-Type"]="application/x-www-form-urlencoded" if form else "application/json"
        payload=(urlencode(data) if form else json.dumps(data)).encode()
    try:
        with build_opener(NoRedirect()).open(Request(url,data=payload,headers=headers,method=method),timeout=20) as response:
            raw=response.read(MAX_RESPONSE+1)
            if len(raw)>MAX_RESPONSE: raise ValueError("GitHub response exceeds size limit.")
            return json.loads(raw),response.headers.get("Link","")
    except HTTPError as exc:
        raise RuntimeError("GitHub request failed (HTTP "+str(exc.code)+"). Check permissions, account and rate limits.") from None
    except URLError:
        raise RuntimeError("GitHub connection failed.") from None

def api(path,method="GET",data=None,access=None):
    if not path.startswith("/") or path.startswith("//"): raise ValueError("Invalid API path")
    return request(API+path,method,data,access or token())[0]

def pages(path):
    if not path.startswith("/") or path.startswith("//"): raise ValueError("Invalid API path")
    url=API+path; access=token(); rows=[]
    for _ in range(100):
        data,links=request(url,access=access)
        if not isinstance(data,list): raise ValueError("Expected GitHub list")
        rows.extend(data)
        next_url=next((m.group(1) for part in links.split(",") if (m:=re.search(r'<([^>]+)>\s*;\s*rel="next"',part))),None)
        if not next_url: return rows
        if not next_url.startswith(API+"/"): raise ValueError("Unexpected pagination URL")
        url=next_url
    raise ValueError("Repository list exceeds pagination limit.")

def client_id():
    root=Path(getattr(sys,"_MEIPASS",Path(__file__).resolve().parents[1]))
    config=root/"github-client-id.txt"
    value=os.environ.get("CATALYST_GITHUB_CLIENT_ID","") or (config.read_text(encoding="utf-8").strip() if config.is_file() else "")
    return value if re.fullmatch(r"[A-Za-z0-9_]{10,128}",value) else ""

def start_device(client):
    value,_=request(AUTH+"/device/code","POST",{"client_id":client,"scope":"repo read:user"},form=True)
    if not isinstance(value,dict) or not all(k in value for k in ("device_code","user_code","expires_in","interval")):
        raise ValueError("Device flow unavailable. Enable it for the registered Catalyst OAuth app.")
    return value

def poll_device(client,device,cancel):
    interval=max(5,int(device["interval"])); end=time.monotonic()+min(1800,int(device["expires_in"]))
    while time.monotonic()<end and not cancel.wait(interval):
        value,_=request(AUTH+"/oauth/access_token","POST",{"client_id":client,"device_code":device["device_code"],
            "grant_type":"urn:ietf:params:oauth:grant-type:device_code"},form=True)
        if value.get("access_token"): return value["access_token"]
        error=value.get("error")
        if error=="authorization_pending": continue
        if error=="slow_down": interval+=5; continue
        raise ValueError("GitHub authorization ended: "+str(error or "unknown response"))
    raise ValueError("Authorization cancelled or expired.")

def validate_and_save(access):
    identity=api("/user",access=access)
    if not isinstance(identity,dict) or not identity.get("login"): raise ValueError("GitHub account lookup failed.")
    remember(access,identity["login"])
    return identity["login"]

def git_auth_environment(env):
    # Scope Basic auth to github.com; no token in URL, argv, persistent git config or receipts.
    access=token()
    encoded=base64.b64encode(("x-access-token:"+access).encode()).decode()
    settings=[("credential.helper",""),("http.https://github.com/.extraHeader","Authorization: Basic "+encoded),
              ("http.followRedirects","false")]
    env["GIT_CONFIG_COUNT"]=str(len(settings))
    for i,(key,value) in enumerate(settings):
        env["GIT_CONFIG_KEY_"+str(i)]=key; env["GIT_CONFIG_VALUE_"+str(i)]=value
    return access,encoded

def repository_status(repository,branch,local_commit):
    from urllib.parse import quote
    from .project_import import github_url
    slug=github_url(repository).removeprefix("https://github.com/").removesuffix(".git")
    if not isinstance(branch,str) or not branch or len(branch)>1024: raise ValueError("Missing branch")
    obj=api("/repos/"+slug+"/branches/"+quote(branch,safe=""))
    sha=obj.get("commit",{}).get("sha","")
    if not re.fullmatch(r"[a-f0-9]{40}",sha): raise ValueError("GitHub did not return a branch commit")
    return {"mode":"repository_status","status":"current" if sha==local_commit else "remote_changed",
            "repository":slug,"branch":branch,"local_commit":local_commit,"remote_commit":sha}

def pull_status(url):
    parts=urlsplit(url)
    if parts.scheme!="https" or parts.netloc!="github.com" or parts.query or parts.fragment:
        raise ValueError("Expected a GitHub pull request URL")
    m=re.fullmatch(r"/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/([1-9][0-9]*)/?",parts.path)
    if not m: raise ValueError("Invalid GitHub pull request URL")
    obj=api("/repos/"+m[1]+"/pulls/"+m[2])
    return {"mode":"pull_status","status":"merged" if obj.get("merged") else obj.get("state","unknown"),
            "pull_request":url,"draft":obj.get("draft"),"mergeable":obj.get("mergeable"),
            "updated_at":obj.get("updated_at"),"base":obj.get("base",{}).get("ref"),"head":obj.get("head",{}).get("ref")}

def latest_release():
    obj,_=request(API+"/repos/SSTGxf/Catalyst/releases/latest")
    return {"mode":"release_check","status":"release_found","tag":obj.get("tag_name"),"published_at":obj.get("published_at"),
            "release_url":obj.get("html_url"),"note":"Review the official release and checksum. No automatic installation."}
