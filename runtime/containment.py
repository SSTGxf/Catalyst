"""Strict Windows job-object lifecycle for approved physical workloads.

Assignment occurs immediately after Popen; this is process cleanup, not a sandbox.
"""
from execution import windows_job


class ProcessJobs:
    def __init__(self):
        self.handles=[]
    def attach(self,proc):
        if proc is None: raise ValueError("Missing process")
        # Do not downgrade silently to root-only cleanup if the OS denies a job.
        handle=windows_job(proc)
        self.handles.append(handle)
        return proc
    def close(self):
        if not self.handles: return
        import ctypes
        from ctypes import wintypes
        close=ctypes.WinDLL("kernel32",use_last_error=True).CloseHandle
        close.argtypes=[wintypes.HANDLE];close.restype=wintypes.BOOL
        for handle in reversed(self.handles):
            close(handle)
        self.handles.clear()
