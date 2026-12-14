"""Bounded subprocess runner. Containment is not a security sandbox."""
import os
import signal
import subprocess

def run_contained(argv, *, cwd=None, timeout=None, stdin=None, stdout=None, stderr=None, env=None):
    # A POSIX process group includes descendants unless they deliberately detach.
    # Windows uses a kill-on-close job when available. Nested job policy may prevent assignment.
    p=subprocess.Popen(argv,cwd=cwd,stdin=stdin,stdout=stdout,stderr=stderr,env=env,
                       shell=False,start_new_session=(os.name=="posix"))
    job=None
    if os.name=="nt":
        try: job=windows_job(p)
        except (OSError,ValueError): pass
    try:
        p.wait(timeout=timeout)
        return subprocess.CompletedProcess(argv,p.returncode)
    except BaseException:
        if os.name=="posix":
            try: os.killpg(p.pid,signal.SIGKILL)
            except ProcessLookupError: pass
        elif job is None:
            try:
                import psutil
                parent=psutil.Process(p.pid)
                for child in parent.children(recursive=True):
                    try: child.kill()
                    except psutil.Error: pass
            except Exception: pass  # Best-effort fallback when job assignment failed.
        try: p.kill()
        except OSError: pass
        p.wait()
        raise
    finally:
        if job is not None:
            import ctypes
            from ctypes import wintypes
            close=ctypes.WinDLL("kernel32",use_last_error=True).CloseHandle
            close.argtypes=[wintypes.HANDLE]; close.restype=wintypes.BOOL
            close(job)

def windows_job(p):
    import ctypes as c
    from ctypes import wintypes as w
    class Basic(c.Structure):
        _fields_=[("PerProcessUserTimeLimit",c.c_longlong),("PerJobUserTimeLimit",c.c_longlong),
            ("LimitFlags",w.DWORD),("MinimumWorkingSetSize",c.c_size_t),("MaximumWorkingSetSize",c.c_size_t),
            ("ActiveProcessLimit",w.DWORD),("Affinity",c.c_size_t),("PriorityClass",w.DWORD),("SchedulingClass",w.DWORD)]
    class Io(c.Structure):
        _fields_=[(name,c.c_ulonglong) for name in ("ReadOperationCount","WriteOperationCount","OtherOperationCount","ReadTransferCount","WriteTransferCount","OtherTransferCount")]
    class Extended(c.Structure):
        _fields_=[("BasicLimitInformation",Basic),("IoInfo",Io),("ProcessMemoryLimit",c.c_size_t),
            ("JobMemoryLimit",c.c_size_t),("PeakProcessMemoryUsed",c.c_size_t),("PeakJobMemoryUsed",c.c_size_t)]
    k=c.WinDLL("kernel32",use_last_error=True)
    k.CreateJobObjectW.argtypes=[c.c_void_p,w.LPCWSTR]; k.CreateJobObjectW.restype=w.HANDLE
    k.SetInformationJobObject.argtypes=[w.HANDLE,c.c_int,c.c_void_p,w.DWORD]; k.SetInformationJobObject.restype=w.BOOL
    k.AssignProcessToJobObject.argtypes=[w.HANDLE,w.HANDLE]; k.AssignProcessToJobObject.restype=w.BOOL
    k.CloseHandle.argtypes=[w.HANDLE]; k.CloseHandle.restype=w.BOOL
    handle=k.CreateJobObjectW(None,None)
    if not handle: raise OSError(c.get_last_error(),"CreateJobObject failed")
    info=Extended(); info.BasicLimitInformation.LimitFlags=0x2000
    if not k.SetInformationJobObject(handle,9,c.byref(info),c.sizeof(info)) or not k.AssignProcessToJobObject(handle,w.HANDLE(int(p._handle))):
        code=c.get_last_error(); k.CloseHandle(handle); raise OSError(code,"Job assignment failed")
    return handle
