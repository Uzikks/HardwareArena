"""PresentMon ETW capture, no injection. Ranking is provisional, not anti-cheat."""
import csv, math, statistics, hashlib, json, os, sys, time, subprocess, threading, ctypes, uuid
from pathlib import Path
from datetime import datetime, timezone
from collections import defaultdict
GAMES={'Valorant':'VALORANT-Win64-Shipping.exe','CS2':'cs2.exe','Fortnite':'FortniteClient-Win64-Shipping.exe','Rainbow Six Siege':'RainbowSix.exe','GTA V':'GTA5.exe'}
PROTOCOL='HA-GAME-2.3-PM2.3.1-V1-FOCUS2'
import telemetry
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)
DATA=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'HardwareArena'

def stats(ms):
    if len(ms)<300 or any(not math.isfinite(x) or x<=0 for x in ms): raise ValueError('Amostra insuficiente ou inválida')
    s=sorted(ms,reverse=True); n=len(s); avg=statistics.mean(s); threshold=max(50,3*statistics.median(s))
    return dict(frames=n,duration_s=sum(s)/1000,fps_avg=1000/avg,fps_1pct_low=1000/statistics.mean(s[:math.ceil(n*.01)]),fps_01pct_low=1000/statistics.mean(s[:math.ceil(n*.001)]),fps_max=1000/min(s),ms_avg=avg,ms_p99=s[max(0,math.floor(n*.01))],stutters=sum(x>threshold for x in s),fps_curve=[])

def parse_capture(path, exe, expected_pid=None):
    groups=defaultdict(list)
    with open(path,encoding='utf-8-sig',newline='') as f:
        reader=csv.DictReader(f); names={x.lower():x for x in reader.fieldnames or []}
        req=['application','processid','swapchainaddress','msbetweenpresents']
        if not all(x in names for x in req): raise ValueError('CSV PresentMon incompatível (métricas v1 esperadas)')
        for row in reader:
            if os.path.basename(row[names['application']]).lower()!=exe.lower(): continue
            if expected_pid is not None and row[names['processid']]!=str(expected_pid): continue
            try: ms=float(row[names['msbetweenpresents']])
            except (ValueError,TypeError): continue
            if math.isfinite(ms) and ms>0: groups[(row[names['processid']],row[names['swapchainaddress']])].append(ms)
    if not groups: raise ValueError('Nenhum quadro do jogo. Confira o processo e permissões ETW.')
    if len({k[0] for k in groups})>1: raise ValueError('Mais de um processo do jogo durante a captura')
    main=max(groups,key=lambda k:len(groups[k])); ms=groups[main]; out=stats(ms)
    # Reject significant competing swapchains rather than silently mix them.
    if any(len(v)>len(ms)*.1 for k,v in groups.items() if k!=main): raise ValueError('Múltiplas swapchains relevantes; capture novamente')
    sec=0.; bucket=[]; curve=[]
    for x in ms:
        sec+=x; bucket.append(x)
        if sec>=1000: curve.append(round(1000*len(bucket)/sec,2)); sec=0.; bucket=[]
    out.update(fps_curve=curve,process=exe,pid=int(main[0]),raw_sha256=hashlib.sha256(Path(path).read_bytes()).hexdigest()); return out

def profile_key(x):
    return '|'.join(str(x[k]).strip().casefold() for k in ('protocol','game','mode','map','resolution','preset','duration_target_s'))

def valid_resolution(value):
    import re
    m=re.fullmatch(r'(\d{3,5})x(\d{3,5})',str(value).strip().lower())
    return bool(m and all(480<=int(n)<=16384 for n in m.groups()))

def eligible(x):
    try:
        nums=[x[k] for k in ('fps_avg','fps_1pct_low','fps_01pct_low','duration_s','foreground_ratio','focus_sampled_s','focus_unknown_s')]
        return (x['protocol']==PROTOCOL and x['source']=='PresentMon ETW' and x['game'] in GAMES and x['process']==GAMES[x['game']] and valid_resolution(x['resolution']) and x['resolution']==x['resolution'].strip().lower() and x['preset']=='Low / FPS ilimitado / VSync off' and x['duration_target_s']==180 and x['mode']=='Deathmatch' and bool(x['map'].strip()) and x['confirmed_settings'] is True and all(type(v) in (int,float) and math.isfinite(v) for v in nums) and 171<=x['duration_s']<=189 and .95<=x['foreground_ratio']<=1 and x.get('focus_losses')==0 and abs(x.get('focus_sampled_s',0)-x['duration_s'])<=8 and 0<=x.get('focus_unknown_s',999)<=2 and 0<x['fps_01pct_low']<=x['fps_1pct_low']<=x['fps_avg']<=10000 and type(x['frames']) is int and 300<=x['frames']<=2000000 and abs(x['frames']/x['duration_s']-x['fps_avg'])<.05 and len(x['raw_sha256'])==64)
    except (KeyError,TypeError,AttributeError,ValueError): return False

def rankings(reports):
    groups=defaultdict(list)
    for r in reports:
        per=defaultdict(dict)
        for x in r.get('real_game_tests',[]):
            if eligible(x): per[profile_key(x)][x['raw_sha256']]=x
        for key, tests in per.items():
            # Three latest distinct captures, not best-of selection.
            latest=list(tests.values())[-3:]
            if len(latest)!=3: continue
            vals=[statistics.median([t[k] for t in latest]) for k in ('fps_avg','fps_1pct_low','fps_01pct_low')]
            groups[key].append((r.get('nickname','?'),vals))
    result={}
    for key, rows in groups.items():
        refs=[max(v[i] for _,v in rows) for i in range(3)]
        result[key]=sorted([(name,round(10000*sum(w*v/ref for w,v,ref in zip((.4,.4,.2),vals,refs))),vals) for name,vals in rows],key=lambda x:(-x[1],x[0].casefold()))
    return result

def render_rank(reports):
    groups=rankings(reports); lines=['HALL OF HARDWARE | FPS REAL','Ranking relativo ao grupo; 3 capturas válidas por perfil. Configurações declaradas; não antifraude.']
    for key,rows in sorted(groups.items()):
        lines.append('\n'+key)
        for i,(name,score,v) in enumerate(rows,1):
            name=''.join(c for c in str(name) if c.isalnum() or c in ' _-')[:40]
            lines.append(f'{i}. {name} | {score} HPS | {v[0]:.1f} FPS | 1% {v[1]:.1f} | 0.1% {v[2]:.1f}')
    if not groups: lines.append('Aguardando três capturas válidas por participante e perfil.')
    return '\n'.join(lines)

def tool_path():
    p=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'tools'/'PresentMon.exe'
    if not p.is_file(): raise FileNotFoundError('PresentMon ausente. Execute COMPILAR_TUDO.bat ou PREPARAR_CAPTURA.ps1 no projeto.')
    return p

def foreground_pid():
    from ctypes import wintypes
    u=ctypes.windll.user32; u.GetForegroundWindow.restype=wintypes.HWND; u.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]; pid=wintypes.DWORD(); hwnd=u.GetForegroundWindow(); u.GetWindowThreadProcessId(hwnd,ctypes.byref(pid)); return pid.value

def game_pids(exe):
    import psutil
    return {p.info['pid'] for p in psutil.process_iter(['pid','name']) if (p.info['name'] or '').lower()==exe.lower()}

def detect_game():
    foreground=foreground_pid(); found=[(name,pid) for name,exe in GAMES.items() for pid in game_pids(exe)]
    focused=[name for name,pid in found if pid==foreground]
    if len(focused)==1: return focused[0]
    if len(found)==1: return found[0][0]
    if not found: raise RuntimeError('Nenhum jogo compatível aberto.')
    raise RuntimeError('Vários jogos abertos. Selecione o jogo ou use F9 dentro dele.')

def capture(profile, cancel, notify, live=lambda x:None):
    from capture_runtime import launch_worker, LiveFrames, FocusTracker
    if sys.platform!='win32': raise RuntimeError('Captura disponível apenas no Windows')
    exe=GAMES[profile['game']]; pids=game_pids(exe)
    if len(pids)!=1: raise RuntimeError('Abra exatamente uma instância do jogo antes de capturar.')
    pid=next(iter(pids)); tool_path(); folder=DATA/'captures'/uuid.uuid4().hex; folder.mkdir(parents=True)
    path=folder/'frames.csv'; log=folder/'capture.log'; duration=profile['duration_target_s']; sampler=None; p=None
    def fail():
        message=log.read_text(encoding='utf-8',errors='replace')[-1800:] if log.exists() else 'Sem log do capturador.'
        if 'access denied' in message.lower(): raise RuntimeError('Windows negou acesso ETW. Execute o Hardware Arena como administrador e tente novamente. '+str(log))
        raise RuntimeError('PresentMon/auxiliar encerrou sem captura válida: '+message+' | '+str(folder))
    try:
        notify(f'Processo identificado: {exe} (PID {pid})')
        p=launch_worker(folder,pid,duration,notify); wait_start=time.monotonic()
        while not (folder/'ready').exists():
            if cancel.is_set(): raise RuntimeError('Cancelado')
            if p.poll() is not None: fail()
            if time.monotonic()-wait_start>45: raise RuntimeError('Auxiliar de captura não iniciou. Confira UAC e a mesma conta do Windows.')
            cancel.wait(.1)
        for i in range(5,0,-1):
            notify(f'Volte ao jogo: {i}s')
            if cancel.wait(1): raise RuntimeError('Cancelado')
        if foreground_pid()!=pid: raise RuntimeError('Jogo não está em primeiro plano. Entre na partida e pressione F9.')
        reader=LiveFrames(pid); before=time.monotonic(); focus=FocusTracker(before,pid,foreground_pid()); (folder/'start').touch()
        sampler=telemetry.Sampler(pid,foreground_pid); sampler.start(); next_ui=before; first_frame=False; last_frames=0; last_frame_update=before; next_pid_check=before+2
        while p.poll() is None:
            now=time.monotonic(); focus.sample(now,foreground_pid())
            if cancel.is_set(): raise RuntimeError('Captura cancelada')
            if now-before>duration+30: raise RuntimeError('Captura excedeu o limite')
            if now>=next_pid_check:
                if pid not in game_pids(exe): raise RuntimeError('O jogo foi fechado durante a captura.')
                next_pid_check=now+2
            if now>=next_ui:
                snapshot=reader.read(path); first_frame=first_frame or snapshot['frames']>0
                if snapshot['frames']!=last_frames: last_frames=snapshot['frames']; last_frame_update=now
                if now-last_frame_update>2: snapshot['fps_current']=None
                snapshot.update(focus.result(),focused=focus.focus,elapsed_s=min(duration,now-before),pid=pid)
                live(snapshot); next_ui=now+.5
                notify(('Capturando' if first_frame else 'Aguardando frames do PresentMon')+f' {min(duration,int(now-before))}/{duration}s'+(' | JOGO FORA DE FOCO' if not focus.focus else ''))
                # Some PresentMon builds buffer CSV writes. Do not invent zero FPS or abort on a temporarily empty file.
            cancel.wait(.1)
        focus.sample(time.monotonic(),foreground_pid())
        if p.poll()!=0 or not path.exists(): fail()
        x=parse_capture(path,exe,pid); x.update(profile,protocol=PROTOCOL,source='PresentMon ETW',**focus.result(),date_utc=datetime.now(timezone.utc).isoformat()); x['comparable']=eligible(x)
        telem=sampler.finish(); sampler=None
        (folder/'telemetry.json').write_text(json.dumps(telem,ensure_ascii=False,allow_nan=False),encoding='utf-8')
        x['telemetry']={k:v for k,v in telem.items() if k not in ('system_series','gpu_series')}
        x['diagnostics']=telemetry.diagnose(x['telemetry'],x)
        return x
    finally:
        if sampler: sampler.finish()
        (folder/'stop').touch()
        if p is not None:
            if p.poll() is None:
                deadline=time.monotonic()+7
                while p.poll() is None and time.monotonic()<deadline: time.sleep(.1)
            if hasattr(p,'close'): p.close()
