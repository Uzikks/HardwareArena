"""Windows capture helper. No injection, no permanent privilege changes."""
import ctypes, csv, math, os, subprocess, sys, time
from collections import defaultdict, deque
from pathlib import Path

NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)

def can_trace():
    if sys.platform != 'win32': return False
    if ctypes.windll.shell32.IsUserAnAdmin(): return True
    from ctypes import wintypes as w
    a=ctypes.windll.advapi32; k=ctypes.windll.kernel32
    sid=ctypes.c_void_p(); member=w.BOOL()
    a.ConvertStringSidToSidW.argtypes=[w.LPCWSTR,ctypes.POINTER(ctypes.c_void_p)]
    a.CheckTokenMembership.argtypes=[w.HANDLE,ctypes.c_void_p,ctypes.POINTER(w.BOOL)]
    k.LocalFree.argtypes=[ctypes.c_void_p]; k.LocalFree.restype=ctypes.c_void_p
    if not a.ConvertStringSidToSidW('S-1-5-32-559',ctypes.byref(sid)): return False
    try: return bool(a.CheckTokenMembership(None,sid,ctypes.byref(member)) and member.value)
    finally: k.LocalFree(sid)

class ElevatedProcess:
    def __init__(self, exe, args):
        from ctypes import wintypes as w
        class SEI(ctypes.Structure):
            _fields_=[('cbSize',w.DWORD),('fMask',w.ULONG),('hwnd',w.HWND),('lpVerb',w.LPCWSTR),('lpFile',w.LPCWSTR),('lpParameters',w.LPCWSTR),('lpDirectory',w.LPCWSTR),('nShow',ctypes.c_int),('hInstApp',w.HINSTANCE),('lpIDList',ctypes.c_void_p),('lpClass',w.LPCWSTR),('hkeyClass',w.HKEY),('dwHotKey',w.DWORD),('hIconOrMonitor',w.HANDLE),('hProcess',w.HANDLE)]
        self.k=ctypes.WinDLL('kernel32',use_last_error=True)
        self.k.WaitForSingleObject.argtypes=[w.HANDLE,w.DWORD]; self.k.WaitForSingleObject.restype=w.DWORD
        self.k.GetExitCodeProcess.argtypes=[w.HANDLE,ctypes.POINTER(w.DWORD)]; self.k.CloseHandle.argtypes=[w.HANDLE]
        s=ctypes.WinDLL('shell32',use_last_error=True); s.ShellExecuteExW.argtypes=[ctypes.POINTER(SEI)]; s.ShellExecuteExW.restype=w.BOOL
        info=SEI(); info.cbSize=ctypes.sizeof(info); info.fMask=0x40|0x100; info.lpVerb='runas'; info.lpFile=str(exe); info.lpParameters=subprocess.list2cmdline(args); info.nShow=0
        ole=ctypes.windll.ole32; hr=ole.CoInitializeEx(None,2)
        try:
            if not s.ShellExecuteExW(ctypes.byref(info)):
                error=ctypes.get_last_error()
                if error==1223: raise RuntimeError('Permissão UAC recusada. Autorize a captura e tente novamente.')
                raise ctypes.WinError(error)
        finally:
            if hr in (0,1): ole.CoUninitialize()
        if not info.hProcess: raise RuntimeError('Windows não retornou o processo elevado.')
        self.handle=info.hProcess
    def poll(self):
        from ctypes import wintypes as w
        status=self.k.WaitForSingleObject(self.handle,0)
        if status==258: return None
        if status!=0: raise ctypes.WinError(ctypes.get_last_error())
        code=w.DWORD()
        if not self.k.GetExitCodeProcess(self.handle,ctypes.byref(code)): raise ctypes.WinError(ctypes.get_last_error())
        return code.value
    def close(self):
        if self.handle: self.k.CloseHandle(self.handle); self.handle=None

def launch_worker(folder,pid,duration,notify):
    args=['--capture-worker',str(folder),str(pid),str(duration)]
    if not getattr(sys,'frozen',False): args.insert(0,str(Path(__file__).with_name('arena.py').resolve()))
    if can_trace():
        env=os.environ.copy(); env['PYINSTALLER_RESET_ENVIRONMENT']='1'
        return subprocess.Popen([sys.executable,*args],creationflags=NO_WINDOW,env=env)
    notify('Autorize a solicitação UAC do Windows para capturar FPS.')
    old=os.environ.get('PYINSTALLER_RESET_ENVIRONMENT')
    os.environ['PYINSTALLER_RESET_ENVIRONMENT']='1'
    try: return ElevatedProcess(sys.executable,args)
    finally:
        if old is None: os.environ.pop('PYINSTALLER_RESET_ENVIRONMENT',None)
        else: os.environ['PYINSTALLER_RESET_ENVIRONMENT']=old

def worker(folder,pid,duration):
    import game_capture as gc
    folder=Path(folder).resolve(); pid=int(pid); duration=int(duration)
    if folder.parent != (gc.DATA/'captures').resolve() or len(folder.name)!=32 or any(c not in '0123456789abcdef' for c in folder.name):
        raise ValueError('Pasta de captura inválida (use a mesma conta do Windows na elevação).')
    if not 15<=duration<=300 or pid<=0: raise ValueError('Parâmetros de captura inválidos.')
    pm=gc.tool_path(); session='HardwareArena_'+folder.name
    # Wait for the GUI countdown, AFTER UAC is accepted.
    (folder/'ready').touch(); limit=time.monotonic()+60
    while not (folder/'start').exists():
        if (folder/'stop').exists() or time.monotonic()>limit: return 2
        time.sleep(.1)
    if (folder/'stop').exists(): return 2
    args=[str(pm),'--process_id',str(pid),'--output_file',str(folder/'frames.csv'),'--timed',str(duration),'--terminate_after_timed','--session_name',session,'--v1_metrics','--no_console_stats']
    with (folder/'capture.log').open('wb') as f:
        p=subprocess.Popen(args,stdout=f,stderr=subprocess.STDOUT,creationflags=NO_WINDOW)
        deadline=time.monotonic()+duration+20
        try:
            while p.poll() is None:
                if (folder/'stop').exists() or time.monotonic()>deadline: return 2
                time.sleep(.15)
            return p.returncode
        finally:
            if p.poll() is None:
                try: subprocess.run([str(pm),'--session_name',session,'--terminate_existing_session'],timeout=5,creationflags=NO_WINDOW,stdout=f,stderr=subprocess.STDOUT)
                except (OSError,subprocess.TimeoutExpired): pass
                if p.poll() is None: p.kill()
                p.wait()

class LiveFrames:
    """Incremental read of complete CSV lines. Ignore other PIDs and partial rows."""
    def __init__(self,pid):
        self.pid=str(pid); self.offset=0; self.pending=b''; self.header=None; self.groups=defaultdict(lambda: {'n':0,'sum':0.,'recent':deque(),'recent_sum':0.})
    def read(self,path):
        try:
            with open(path,'rb') as f:
                f.seek(self.offset); block=f.read(2*1024*1024); self.offset=f.tell()
        except (FileNotFoundError,PermissionError): return self.snapshot()
        lines=(self.pending+block).split(b'\n'); self.pending=lines.pop()
        for line in lines:
            if not line.strip(): continue
            try: values=next(csv.reader([line.decode('utf-8-sig').rstrip('\r')]))
            except (UnicodeError,csv.Error,StopIteration): continue
            if self.header is None:
                self.header={name.lower():i for i,name in enumerate(values)}
                if not {'processid','swapchainaddress','msbetweenpresents'}<=self.header.keys(): raise ValueError('CSV sem métricas v1 do PresentMon.')
                continue
            try:
                if values[self.header['processid']]!=self.pid: continue
                ms=float(values[self.header['msbetweenpresents']]); chain=values[self.header['swapchainaddress']]
            except (ValueError,IndexError): continue
            if not math.isfinite(ms) or ms<=0: continue
            g=self.groups[chain]; g['n']+=1; g['sum']+=ms; g['recent'].append(ms); g['recent_sum']+=ms
            while len(g['recent'])>1 and g['recent_sum']-g['recent'][0]>=1000: g['recent_sum']-=g['recent'].popleft()
        return self.snapshot()
    def snapshot(self):
        if not self.groups: return {'frames':0,'fps_current':None,'fps_avg':None}
        g=max(self.groups.values(),key=lambda x:x['n'])
        return {'frames':g['n'],'fps_current':1000*len(g['recent'])/g['recent_sum'],'fps_avg':1000*g['n']/g['sum']}

class FocusTracker:
    def __init__(self,t,pid,actual):
        self.last=t; self.pid=pid; self.focus=actual==pid; self.total=0.; self.good=0.; self.unknown=0.; self.losses=0; self.away=0.; self.max_away=0.
    def sample(self,t,actual):
        dt=max(0,t-self.last); self.last=t; self.total+=dt
        # Long scheduler gaps are unknown rather than assumed to be gameplay.
        known=min(dt,.5); self.unknown+=dt-known
        if self.focus: self.good+=known
        else: self.away+=known
        now=actual==self.pid
        if self.focus and not now: self.losses+=1; self.away=0.
        if not self.focus and now: self.max_away=max(self.max_away,self.away); self.away=0.
        self.focus=now
    def result(self):
        return {'foreground_ratio':self.good/self.total if self.total else 0.,'foreground_s':self.good,'focus_sampled_s':self.total,'focus_unknown_s':self.unknown,'focus_losses':self.losses,'max_focus_loss_s':max(self.away,self.max_away)}
