"""Interactive Windows game input, restricted to the launched foreground process."""
import ctypes as C
from ctypes import wintypes as W
import os
import time

class Desktop:
    def __init__(self,pid):
        if os.name!="nt": raise RuntimeError("CAR requires an interactive Windows desktop")
        self.pid=pid
        self.u=C.WinDLL("user32",use_last_error=True)
        self.u.SetProcessDPIAware()
        for name,args,result in (
            ("GetForegroundWindow",[],W.HWND),
            ("GetWindowThreadProcessId",[W.HWND,C.POINTER(W.DWORD)],W.DWORD),
            ("GetClientRect",[W.HWND,C.POINTER(W.RECT)],W.BOOL),
            ("ClientToScreen",[W.HWND,C.POINTER(W.POINT)],W.BOOL),
            ("GetCursorPos",[C.POINTER(W.POINT)],W.BOOL),
            ("GetAsyncKeyState",[C.c_int],C.c_short),
            ("SetCursorPos",[C.c_int,C.c_int],W.BOOL),
            ("MapVirtualKeyW",[W.UINT,W.UINT],W.UINT),
            ("SetForegroundWindow",[W.HWND],W.BOOL),
            ("IsWindowVisible",[W.HWND],W.BOOL),
            ("IsIconic",[W.HWND],W.BOOL),
            ("PostMessageW",[W.HWND,W.UINT,W.WPARAM,W.LPARAM],W.BOOL),
            ("GetSystemMetrics",[C.c_int],C.c_int)):
            f=getattr(self.u,name); f.argtypes=args; f.restype=result
        self.callback_type=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
        self.u.EnumWindows.argtypes=[self.callback_type,W.LPARAM]; self.u.EnumWindows.restype=W.BOOL
        self.hwnd=None
        self.injected=set()

    def down(self,key):
        return bool(self.u.GetAsyncKeyState(key)&0x8000)

    def emergency(self):
        if self.down(0x7B): raise RuntimeError("CAR stopped by F12")

    def owner(self,hwnd):
        p=W.DWORD()
        self.u.GetWindowThreadProcessId(hwnd,C.byref(p))
        return p.value

    def acquire(self,proc,timeout=40):
        deadline=time.monotonic()+timeout
        next_focus=0
        while time.monotonic()<deadline:
            self.emergency()
            if proc.poll() is not None: raise RuntimeError("Target exited before window acquisition")
            hwnd=self.u.GetForegroundWindow()
            if hwnd and self.owner(hwnd)==self.pid and self.u.IsWindowVisible(hwnd) and not self.u.IsIconic(hwnd):
                self.hwnd=hwnd
                return
            if time.monotonic()>=next_focus:
                candidates=[]
                @self.callback_type
                def collect(window,param):
                    if self.owner(window)==self.pid and self.u.IsWindowVisible(window) and not self.u.IsIconic(window):
                        rect=W.RECT()
                        if self.u.GetClientRect(window,C.byref(rect)):
                            area=(rect.right-rect.left)*(rect.bottom-rect.top)
                            if area>=4096: candidates.append((area,window))
                    return True
                self.u.EnumWindows(collect,0)
                if candidates:
                    self.u.SetForegroundWindow(max(candidates)[1])
                next_focus=time.monotonic()+1
            # Windows can deny focus. Never inject input into a different process.
            time.sleep(.05)
        raise RuntimeError("Target did not become foreground; select the launched game window")

    def bounds(self):
        self.emergency()
        if not self.hwnd or self.u.GetForegroundWindow()!=self.hwnd or self.owner(self.hwnd)!=self.pid or self.u.IsIconic(self.hwnd):
            raise RuntimeError("Target lost foreground focus or window identity")
        rect=W.RECT(); point=W.POINT(0,0)
        if not self.u.GetClientRect(self.hwnd,C.byref(rect)) or not self.u.ClientToScreen(self.hwnd,C.byref(point)):
            raise RuntimeError("Cannot read target client bounds")
        w,h=rect.right-rect.left,rect.bottom-rect.top
        x,y=point.x,point.y
        vx,vy,vw,vh=(self.u.GetSystemMetrics(i) for i in (76,77,78,79))
        if w<64 or h<64 or x<vx or y<vy or x+w>vx+vw or y+h>vy+vh:
            raise RuntimeError("Target client must be fully on screen")
        return x,y,w,h

    def cursor(self,bounds):
        point=W.POINT()
        if not self.u.GetCursorPos(C.byref(point)): raise RuntimeError("Cannot read mouse position")
        x,y,w,h=bounds
        a,b=point.x-x,point.y-y
        return (a,b) if 0<=a<w and 0<=b<h else None

    def send(self,kind,code,down):
        # SendInput reports insertion success; games may still ignore synthetic input.
        ULONG_PTR=C.c_size_t
        class K(C.Structure):
            _fields_=[("vk",W.WORD),("scan",W.WORD),("flags",W.DWORD),("time",W.DWORD),("extra",ULONG_PTR)]
        class M(C.Structure):
            _fields_=[("dx",W.LONG),("dy",W.LONG),("data",W.DWORD),("flags",W.DWORD),("time",W.DWORD),("extra",ULONG_PTR)]
        class H(C.Structure):
            _fields_=[("msg",W.DWORD),("lo",W.WORD),("hi",W.WORD)]
        class U(C.Union):
            _fields_=[("ki",K),("mi",M),("hi",H)]
        class I(C.Structure):
            _fields_=[("type",W.DWORD),("u",U)]
        item=I()
        if kind=="key":
            scan=self.u.MapVirtualKeyW(code,0)
            if not scan: raise RuntimeError("Unsupported keyboard scan code")
            item.type=1; item.u.ki=K(0,scan,0x8|(0 if down else 2)|(1 if code in (0x25,0x26,0x27,0x28) else 0),0,0)
        else:
            item.type=0; item.u.mi=M(0,0,0,{("left",True):2,("left",False):4,("right",True):8,("right",False):16}[(code,down)],0,0)
        self.u.SendInput.argtypes=[W.UINT,C.POINTER(I),C.c_int]; self.u.SendInput.restype=W.UINT
        if self.u.SendInput(1,C.byref(item),C.sizeof(item))!=1: raise RuntimeError("Windows rejected input injection")
        if down: self.injected.add((kind,code))
        else: self.injected.discard((kind,code))

    def apply(self,e,size):
        x,y,w,h=self.bounds()
        if [w,h]!=size: raise RuntimeError("Client size changed from recorded workload")
        if e["kind"]=="move":
            if not self.u.SetCursorPos(x+e["x"],y+e["y"]): raise RuntimeError("Mouse move failed")
        else:
            if e["kind"]=="button" and e["down"] and self.cursor((x,y,w,h)) is None:
                raise RuntimeError("Mouse is outside target client")
            self.send(e["kind"],e["code"],e["down"])

    def release(self):
        for kind,code in list(self.injected):
            try: self.send(kind,code,False)
            except RuntimeError: pass

    def screenshot(self,size):
        from PIL import ImageGrab
        x,y,w,h=self.bounds()
        if [w,h]!=size: raise RuntimeError("Client size changed")
        im=ImageGrab.grab(bbox=(x,y,x+w,y+h),all_screens=True).convert("RGB")
        if self.bounds()!=(x,y,w,h) or im.size!=(w,h): raise RuntimeError("Target moved during capture")
        if all(lo==hi for lo,hi in im.getextrema()):
            raise RuntimeError("Uniform screenshot; capture may be blank or unavailable")
        return im

    def close(self):
        if self.hwnd and self.owner(self.hwnd)==self.pid:
            self.u.PostMessageW(self.hwnd,0x10,0,0)
