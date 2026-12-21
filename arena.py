"""Hardware Arena: local, synthetic Windows gaming benchmark. No network/upload."""
import os, sys, time, json, math, statistics, platform, hashlib, ctypes, subprocess, threading, queue, csv, re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

from peripherals import PS_EXTRA, display_modes, normalize, report_lines, CATEGORIES, raw_input_devices

VERSION = '2.3.0'
import game_capture as gc
import telemetry
PROTOCOL = 'HA-1080P-1.0-PY312-GL512'
CREATE_NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)
GIB = 1024**3

def emit(kind, **kwargs):
    print(json.dumps({'kind':kind, **kwargs}, ensure_ascii=True), flush=True)

def run_cmd(args, timeout=60):
    p = subprocess.run(args, capture_output=True, timeout=timeout, creationflags=CREATE_NO_WINDOW)
    if p.returncode: raise RuntimeError(p.stderr.decode('utf-8', 'replace')[:500] or f'Exit {p.returncode}')
    return p.stdout.decode('utf-8-sig', 'replace').strip()

PS = r'''
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
function Info($class, $props) {
  try { @(Get-CimInstance -ClassName $class -ErrorAction Stop | Select-Object -Property $props) }
  catch { @() }
}
[ordered]@{
 cpu = @(Info 'Win32_Processor' @('Name','Manufacturer','NumberOfCores','NumberOfLogicalProcessors','MaxClockSpeed'))
 gpu = @(Info 'Win32_VideoController' @('Name','AdapterCompatibility','DriverVersion','VideoProcessor'))
 board = @(Info 'Win32_BaseBoard' @('Manufacturer','Product','Version'))
 ram = @(Info 'Win32_PhysicalMemory' @('Manufacturer','PartNumber','Capacity','Speed','ConfiguredClockSpeed','SMBIOSMemoryType','DeviceLocator'))
 disk = @(Info 'Win32_DiskDrive' @('Model','Size','InterfaceType','MediaType'))
 os = @(Info 'Win32_OperatingSystem' @('Caption','Version','BuildNumber','OSArchitecture'))
 bios = @(Info 'Win32_BIOS' @('Manufacturer','SMBIOSBIOSVersion'))
} | ConvertTo-Json -Depth 6 -Compress
'''

def dxgi_adapters():
    # IDXGIFactory1::EnumAdapters1 (slot 12), IDXGIAdapter1::GetDesc1 (slot 10).
    import uuid
    from ctypes import wintypes as w
    class GUID(ctypes.Structure): _fields_ = [('data', ctypes.c_ubyte*16)]
    class LUID(ctypes.Structure): _fields_ = [('low',w.DWORD),('high',w.LONG)]
    class DESC(ctypes.Structure):
        _fields_=[('Description',w.WCHAR*128),('VendorId',w.UINT),('DeviceId',w.UINT),('SubSysId',w.UINT),('Revision',w.UINT),('DedicatedVideoMemory',ctypes.c_size_t),('DedicatedSystemMemory',ctypes.c_size_t),('SharedSystemMemory',ctypes.c_size_t),('AdapterLuid',LUID),('Flags',w.UINT)]
    def method(ptr, slot, result, *args):
        table=ctypes.cast(ptr,ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        return ctypes.WINFUNCTYPE(result,ctypes.c_void_p,*args)(table[slot])
    def release(ptr): method(ptr,2,w.ULONG)(ptr)
    iid=GUID.from_buffer_copy(uuid.UUID('770aae78-f26f-4dba-a829-253c83d1b387').bytes_le)
    f=ctypes.c_void_p(); create=ctypes.WinDLL('dxgi').CreateDXGIFactory1
    create.argtypes=[ctypes.POINTER(GUID),ctypes.POINTER(ctypes.c_void_p)]; create.restype=ctypes.c_long
    if create(ctypes.byref(iid),ctypes.byref(f)) < 0: return []
    out=[]
    try:
        for i in range(32):
            a=ctypes.c_void_p()
            if method(f,12,ctypes.c_long,w.UINT,ctypes.POINTER(ctypes.c_void_p))(f,i,ctypes.byref(a)) < 0: break
            try:
                d=DESC()
                if method(a,10,ctypes.c_long,ctypes.POINTER(DESC))(a,ctypes.byref(d)) >= 0 and not d.Flags & 2:
                    out.append({'name':d.Description,'dedicated_vram_bytes':int(d.DedicatedVideoMemory),'shared_memory_bytes':int(d.SharedSystemMemory),'vendor_id':int(d.VendorId),'device_id':int(d.DeviceId)})
            finally: release(a)
    finally: release(f)
    return out

def inventory():
    if os.name!='nt': raise RuntimeError('Inventário automático requer Windows.')
    data=json.loads(run_cmd(['powershell.exe','-NoProfile','-NonInteractive','-Command',PS],90))
    for k,v in data.items():
        if not isinstance(v,list): data[k]=[v] if v else []
    try: data['dxgi']=dxgi_adapters()
    except Exception as e: data['dxgi']=[]; data['dxgi_error']=str(e)
    try:
        raw=json.loads(run_cmd(['powershell.exe','-NoProfile','-NonInteractive','-Command',PS_EXTRA],55))
    except Exception:
        raw={'issues':['Consulta de periféricos falhou ou excedeu o limite de tempo.']}
    try: modes=display_modes()
    except Exception:
        modes=[]; raw.setdefault('issues',[]).append('Modos de vídeo indisponíveis.')
    try:
        extra=raw_input_devices()
        existing=raw.get('devices') or []
        if isinstance(existing,dict): existing=[existing]
        keys={(str(d.get('Class','')).casefold(),str(d.get('VID','')).upper(),str(d.get('PID','')).upper()) for d in existing}
        for d in extra:
            key=(d['Class'].casefold(),d['VID'].upper(),d['PID'].upper())
            if key not in keys: existing.append(d); keys.add(key)
        raw['devices']=existing
    except Exception:
        raw.setdefault('issues',[]).append('Raw Input indisponível.')
    data['peripherals']=normalize(raw,modes)
    data['ram_total_bytes']=sum(int(x.get('Capacity') or 0) for x in data['ram'])
    return data

def cpu_worker(deadline):
    n=0
    while time.perf_counter()<deadline:
        hashlib.pbkdf2_hmac('sha256', b'HardwareArena/v1', b'fixed-workload', 60000, dklen=32)
        n+=1
    return n

def cpu_round(threads, seconds):
    start=time.perf_counter(); deadline=start+seconds
    if threads==1: count=cpu_worker(deadline)
    else:
        with ThreadPoolExecutor(max_workers=threads) as pool:
            count=sum(pool.map(cpu_worker,[deadline]*threads))
    return count/(time.perf_counter()-start)

def cpu_bench():
    threads=os.cpu_count() or 1
    if hasattr(os,'sched_getaffinity'): threads=len(os.sched_getaffinity(0))
    cpu_round(1,0.4)
    single=[]; multi=[]
    for i in range(3):
        emit('progress',message=f'CPU single-core: rodada {i+1}/3',percent=15+i*5)
        single.append(cpu_round(1,1.5))
    for i in range(3):
        emit('progress',message=f'CPU multi-core: rodada {i+1}/3',percent=30+i*5)
        multi.append(cpu_round(threads,2.5))
    return {'single_ops_s':statistics.median(single),'multi_ops_s':statistics.median(multi),'single_runs':single,'multi_runs':multi,'threads':threads,'method':'PBKDF2-HMAC-SHA256 60000 iterations / op (OpenSSL)'}

def memory_bench():
    n=32*1024*1024
    src=ctypes.create_string_buffer(n); dst=ctypes.create_string_buffer(n)
    ctypes.memset(src, 0x5a, n); ctypes.memmove(dst,src,n)
    runs=[]
    for _ in range(3):
        count=0; start=time.perf_counter()
        while time.perf_counter()-start<1.0:
            ctypes.memmove(dst,src,n); count+=1
        runs.append(count*n/(time.perf_counter()-start)/1e9)
    return {'copy_GB_s':statistics.median(runs),'runs':runs,'method':'32 MiB sequential memmove, bytes copied (not total bus traffic)'}

VS='''#version 330
out vec2 uv;
void main(){vec2 p=vec2((gl_VertexID<<1)&2,gl_VertexID&2); uv=p; gl_Position=vec4(p*2.0-1.0,0,1);}
'''
FS='''#version 330
in vec2 uv; out vec4 color;
uniform sampler2D tex; uniform float phase; uniform int layer;
void main(){
 vec2 p=uv; vec3 a=texture(tex,p*3.0+phase*0.007).rgb;
 vec3 b=texture(tex,p*7.0+vec2(phase*0.003,0.1)).rgb;
 vec3 n=normalize(vec3(a.rg-b.gb,0.6)); vec3 light=vec3(0.05);
 for(int i=0;i<16;i++){
  float f=float(i)*0.392699+phase*0.015+float(layer)*0.13;
  vec3 v=vec3(vec2(cos(f),sin(f))*0.7+0.5-p,0.2+float(i%4)*0.12);
  float d=dot(v,v); vec3 l=normalize(v);
  float diffuse=max(dot(n,l),0.0); float spec=pow(max(dot(n,normalize(l+vec3(0,0,1))),0.0),16.0);
  light+=(diffuse*a+spec*b)*0.12/(0.2+d);
 }
 color=vec4(light/(1.0+light),0.3);
}
'''

def frame_stats(ms):
    if not ms or any(not math.isfinite(x) or x<=0 for x in ms): raise ValueError('Frametimes inválidos')
    slow=sorted(ms,reverse=True)[:max(1,math.ceil(len(ms)*.01))]
    return {'frames':len(ms),'fps_avg':1000/statistics.mean(ms),'fps_1pct_low':1000/statistics.mean(slow),'ms_p99':sorted(ms)[max(0,math.ceil(len(ms)*.99)-1)]}

def gpu_bench(backend=None):
    import moderngl
    ctx=moderngl.create_standalone_context(require=330,**({'backend':backend} if backend else {}))
    try:
        renderer=ctx.info.get('GL_RENDERER','unknown'); vendor=ctx.info.get('GL_VENDOR','unknown')
        if any(x in renderer.lower() for x in ('llvmpipe','softpipe','swiftshader','basic render','gdi generic','software rasterizer','swrast','lavapipe','warp')):
            raise RuntimeError('Renderizador por software detectado: '+renderer)
        prog=ctx.program(vertex_shader=VS,fragment_shader=FS)
        vao=ctx.vertex_array(prog,[])
        # Deterministic 512x512 RGBA texture; no downloaded assets.
        import random
        tex=ctx.texture((512,512),4,random.Random(12345).randbytes(512*512*4)); tex.build_mipmaps(); tex.use(0); prog['tex'].value=0
        fbo=ctx.simple_framebuffer((1920,1080),components=4,dtype='f1'); fbo.use(); ctx.viewport=(0,0,1920,1080)
        ctx.enable(moderngl.BLEND); ctx.blend_func=moderngl.SRC_ALPHA,moderngl.ONE_MINUS_SRC_ALPHA
        def frame(i):
            fbo.clear(0,0,0,1); prog['phase'].value=float(i%120)
            for j in range(4):
                prog['layer'].value=j; vao.render(mode=moderngl.TRIANGLES,vertices=3)
            ctx.finish()
        for i in range(8): frame(i)
        runs=[]; all_ms=[]
        for r in range(3):
            emit('progress',message=f'GPU 1080p: rodada {r+1}/3 • {renderer}',percent=62+r*11)
            ms=[]; begin=time.perf_counter()
            for i in range(120):
                start=time.perf_counter(); frame(i); ms.append((time.perf_counter()-start)*1000)
                if time.perf_counter()-begin>10: break
            if len(ms)<10: raise RuntimeError('GPU muito lenta ou instável: amostra insuficiente.')
            runs.append(frame_stats(ms)); all_ms.extend(ms)
        return {'renderer':renderer,'vendor':vendor,'gl_version':ctx.info.get('GL_VERSION'),'resolution':'1920x1080 offscreen','fps_avg':statistics.median([r['fps_avg'] for r in runs]),'fps_1pct_low':frame_stats(all_ms)['fps_1pct_low'],'runs':runs,'frames':len(all_ms),'method':'OpenGL 3.3, 4 blended passes, 16 lights, synchronized wall time; synthetic FPS, not game FPS'}
    finally: ctx.release()

def nvidia_temp():
    try: return run_cmd(['nvidia-smi','--query-gpu=name,temperature.gpu','--format=csv,noheader,nounits'],5)
    except Exception: return None

def worker():
    out={'version':VERSION,'protocol':PROTOCOL,'date_utc':datetime.now(timezone.utc).isoformat(),'python':platform.python_version(),'errors':{}}
    emit('progress',message='Lendo componentes do PC...',percent=3)
    try: out['hardware']=inventory()
    except Exception as e: out['errors']['inventory']=str(e); out['hardware']={}
    emit('inventory',hardware=out['hardware'])
    if '--inventory' in sys.argv: emit('result',report=out); return
    out['nvidia_temp_before']=nvidia_temp()
    for key,fn in [('cpu',cpu_bench),('memory',memory_bench),('gpu',gpu_bench)]:
        try:
            if key=='memory': emit('progress',message='Testando cópia da memória RAM...',percent=52)
            out[key]=fn()
        except Exception as e: out['errors'][key]=str(e)
    out['nvidia_temp_after']=nvidia_temp()
    emit('result',report=out)

def valid(report):
    try:
        vals=[report['cpu']['single_ops_s'],report['cpu']['multi_ops_s'],report['gpu']['fps_avg']]
        return report['protocol']==PROTOCOL and report['python'].startswith('3.12.') and not any(x in report.get('errors',{}) for x in ('cpu','gpu','inventory')) and bool(report.get('hardware',{}).get('cpu')) and isinstance(report['gpu'].get('renderer'),str) and bool(report['gpu']['renderer']) and all(isinstance(v,(int,float)) and not isinstance(v,bool) and math.isfinite(v) and v>0 for v in vals)
    except (KeyError,TypeError,AttributeError): return False

def ranking(reports, mode='geral'):
    weights=(.65,.25,.10) if mode=='geral' else (.35,.50,.15)
    rows=[]
    for r in reports:
        if valid(r): rows.append((r,[r['gpu']['fps_avg'],r['cpu']['single_ops_s'],r['cpu']['multi_ops_s']]))
    if not rows: return []
    refs=[max(v[i] for _,v in rows) for i in range(3)]
    return sorted([(r,round(10000*sum(w*x/m for w,x,m in zip(weights,v,refs)))) for r,v in rows],key=lambda z:z[1],reverse=True)

def clean(s): return re.sub(r'[\r\n`@<>*_~|\\]', ' ',str(s or 'Não informado')).strip()[:180]
def gb(n): return f'{int(n)/GIB:.1f} GB' if n else 'Não informado'
def field(x,k): return x.get(k) or 'Não informado'
def gpu_label(x):
    name=clean(x.get('name')); n=x.get('dedicated_vram_bytes') or 0
    # Label commercial capacity only when this particular model is unambiguous.
    if re.fullmatch(r'NVIDIA GeForce RTX 4070 Ti',name,re.I) and 11*GIB<n<=12*GIB:
        return f'{name} 12 GB ({gb(n)} dedicada reportada)'
    return f'{name} ({gb(n)} dedicada)'
def summary(r, full=False):
    h=r.get('hardware',{}); cpu=h.get('cpu',[]); board=h.get('board',[]); ram=h.get('ram',[]); dx=h.get('dxgi',[])
    cpu_name=' / '.join(clean(x.get('Name')) for x in cpu) or 'Não detectado'
    gpu_names=' / '.join(gpu_label(x) for x in dx) or ' / '.join(clean(x.get('Name')) for x in h.get('gpu',[])) or 'Não detectada'
    board_name=' / '.join(f"{clean(x.get('Manufacturer'))} {clean(x.get('Product'))}" for x in board) or 'Não detectada'
    rt={20:'DDR',21:'DDR2',24:'DDR3',26:'DDR4',34:'DDR5',35:'LPDDR5'}
    ram_desc=' / '.join(f"{gb(x.get('Capacity'))} {rt.get(x.get('SMBIOSMemoryType'),'')} {clean(x.get('Manufacturer'))} {clean(x.get('PartNumber'))} @ {x.get('ConfiguredClockSpeed') or x.get('Speed') or '?'} MT/s" for x in ram)
    lines=[f"## 🖥️・{clean(r.get('nickname'))}",f"> ⚙️ CPU: {cpu_name}",f"> 🎮 GPU: {gpu_names}",f"> 🧩 MOBO: {board_name}",f"> 🧠 RAM: {gb(h.get('ram_total_bytes'))} ({len(ram)} módulos)",f"> ⚡ Fonte: {clean(r.get('psu'))}"]
    if ram_desc:
        configs=[(x.get('Capacity'),rt.get(x.get('SMBIOSMemoryType'),''),clean(x.get('Manufacturer')),clean(x.get('PartNumber')),x.get('ConfiguredClockSpeed') or x.get('Speed') or '?') for x in ram]
        if not full and len(configs)>1 and all(x==configs[0] for x in configs):
            size,kind,brand,part,speed=configs[0]; lines.append(f'RAM: {len(configs)} × {gb(size)} {kind} {brand} {part} @ {speed} MT/s')
        else: lines.append('RAM: '+ram_desc)
    for d in h.get('disk',[]):
        model=clean(d.get('Model'))
        if not full: model=re.sub(r'\s+(SCSI Disk Device|USB Device|ATA Device)$','',model,flags=re.I)
        lines.append(f"SSD/HD: {model} • {gb(d.get('Size'))}")
    for g in h.get('gpu',[]): lines.append(f"Driver: {clean(g.get('Name'))} • {clean(g.get('DriverVersion'))}")
    extra=report_lines(h,r.get('manual_peripherals',{}),full=full)
    if extra: lines.extend(['','**Periféricos e setup**',*extra,''])
    c=r.get('cpu',{}); g=r.get('gpu',{}); m=r.get('memory',{})
    if c: lines.extend([f"CPU single: {c['single_ops_s']:.2f} ops/s",f"CPU multi: {c['multi_ops_s']:.2f} ops/s ({c['threads']} threads)"])
    if g: lines.extend([f"GPU testada: {clean(g['renderer'])}",f"GPU 1080p sintético: {g['fps_avg']:.2f} FPS",f"1% low sintético: {g['fps_1pct_low']:.2f} FPS"])
    if m: lines.append(f"RAM cópia: {m['copy_GB_s']:.2f} GB/s")
    for k in ('before','after'):
        if r.get('nvidia_temp_'+k): lines.append(f"Temperatura NVIDIA ({'antes' if k=='before' else 'depois'}): {r['nvidia_temp_'+k]} °C")
    for x in r.get('game_tests',[]): lines.append(f"Jogo (CSV manual): {clean(x['profile'])} • {x['fps_avg']:.1f} FPS • 1% low {x['fps_1pct_low']:.1f} • {x['frames']} frames")
    for x in r.get('real_game_tests',[]):
        lines.append(f"Jogo real: {clean(x['game'])} / {clean(x['map'])} • {x['fps_avg']:.1f} FPS • 1% {x['fps_1pct_low']:.1f} • 0.1% {x['fps_01pct_low']:.1f} • {'elegível (declarado)' if gc.eligible(x) else 'não comparável'}")
        if 'focus_losses' in x: lines.append(f"Foco: {x['foreground_ratio']:.1%} • perdas: {x['focus_losses']} • tempo observado: {x['focus_sampled_s']:.1f}s")
        if x.get('telemetry'):
            if full: lines.extend(telemetry.report_lines(x['telemetry'],x.get('diagnostics',[])))
            else: lines.extend('Diagnóstico: '+n['title'] for n in x.get('diagnostics',[]))
    lines.append('Protocolo: '+str(r.get('protocol','?'))+' | '+('Comparável (sintético)' if valid(r) else 'Incompleto/não comparável'))
    for k,e in r.get('errors',{}).items(): lines.append(f"Falha {k}: {clean(e)}")
    return '\n'.join(lines)

def import_frames(path, profile, process_filter=''):
    with open(path,encoding='utf-8-sig',newline='') as f:
        sample=f.read(4096); f.seek(0)
        try: dialect=csv.Sniffer().sniff(sample,delimiters=',;\t')
        except csv.Error: dialect=csv.excel
        reader=csv.DictReader(f,dialect=dialect)
        cols={x.strip().lower():x for x in (reader.fieldnames or [])}
        col=next((cols[x] for x in ('msbetweenpresents','frametime','frametime (ms)','frame time (ms)') if x in cols),None)
        if not col: raise ValueError('CSV precisa ter MsBetweenPresents ou FrameTime em milissegundos.')
        app=next((cols[x] for x in ('application','processname','process') if x in cols),None)
        swap=cols.get('swapchainaddress'); pid=cols.get('processid'); identities=set(); ms=[]
        for row in reader:
            if process_filter and app and process_filter.lower() not in (row.get(app) or '').lower(): continue
            try: v=float(str(row.get(col,'')).replace(',','.'))
            except ValueError: continue
            if not math.isfinite(v) or v<=0: continue
            identities.add(tuple(row.get(k,'') for k in (app,pid,swap) if k)); ms.append(v)
        if len(identities)>1: raise ValueError('CSV contém múltiplos processos/swapchains. Exporte apenas a captura do jogo.')
        if len(ms)<300: raise ValueError('Capture pelo menos 300 frames válidos.')
        return {'profile':profile,'source':'CSV manual; não verificado','duration_s':sum(ms)/1000,**frame_stats(ms)}

def gui():
    import tkinter as tk
    from tkinter import ttk, filedialog, messagebox, simpledialog
    if sys.platform=='win32':
        try: ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except (AttributeError,OSError): pass
    root=tk.Tk(); root.title('HARDWARE ARENA | Gaming benchmark'); root.geometry('1130x790'); root.minsize(820,580)
    bg='#10131c'; fg='#e6eaf4'; panel='#1c2230'; accent='#8a7afa'; root.configure(bg=bg)
    style=ttk.Style(root); style.theme_use('clam')
    style.configure('.',background=bg,foreground=fg,fieldbackground=panel,font=('Segoe UI',10))
    style.configure('TButton',background=panel,foreground=fg,padding=8); style.map('TButton',background=[('active','#383453'),('disabled','#22242e')]); style.configure('Accent.TButton',background='#5945bd',foreground='white'); style.configure('TEntry',fieldbackground=panel,foreground=fg,insertcolor=fg)
    style.configure('TNotebook.Tab',padding=(16,9)); style.configure('Horizontal.TProgressbar',background=accent,troughcolor=panel); style.configure('Treeview',background=panel,fieldbackground=panel,foreground=fg,rowheight=29); style.configure('Treeview.Heading',background='#292f42',foreground=fg); style.map('Treeview',background=[('selected','#5945bd')])
    header=ttk.Frame(root,padding=(20,16)); header.pack(fill='x'); tk.Label(header,text='HARDWARE ARENA',font=('Segoe UI',24,'bold'),bg=bg,fg=fg).pack(anchor='w'); ttk.Label(header,text='GAMING POWER SCORE  /  BENCHMARK LOCAL  /  '+VERSION,foreground='#a7a9c4').pack(anchor='w')
    tabs=ttk.Notebook(root); tabs.pack(fill='both',expand=True,padx=20,pady=(0,14)); test=ttk.Frame(tabs,padding=12); leaderboard=ttk.Frame(tabs,padding=12); tabs.add(test,text='Meu PC'); setup=ttk.Frame(tabs,padding=12); tabs.add(setup,text='Periféricos e setup'); advanced=ttk.Frame(tabs,padding=12); tabs.add(advanced,text='Inventário avançado'); tabs.add(leaderboard,text='Ranking do servidor')
    nickname=tk.StringVar(); psu=tk.StringVar(); manual={k:tk.StringVar() for k in CATEGORIES if k!='Fonte'}; status=tk.StringVar(value='Pronto. Feche jogos e programas pesados antes de testar.'); progress=tk.DoubleVar(); mode=tk.StringVar(value='geral'); state={'report':None,'process':None,'runid':0,'reports':{},'ranktext':''}; events=queue.Queue()
    fields=ttk.Frame(test); fields.pack(fill='x'); ttk.Label(fields,text='Nickname Discord').pack(side='left'); ttk.Entry(fields,textvariable=nickname,width=23).pack(side='left',padx=8); ttk.Label(fields,text='Fonte (manual)').pack(side='left',padx=(14,0)); ttk.Entry(fields,textvariable=psu,width=28).pack(side='left',padx=8)
    actions=ttk.Frame(test); actions.pack(fill='x',pady=12)
    def text_area(parent):
        frame=ttk.Frame(parent); frame.pack(fill='both',expand=True); scrollbar=ttk.Scrollbar(frame); scrollbar.pack(side='right',fill='y'); txt=tk.Text(frame,bg=panel,fg=fg,insertbackground=fg,relief='flat',padx=12,pady=12,wrap='word',font=('Consolas',10),yscrollcommand=scrollbar.set); txt.pack(fill='both',expand=True); scrollbar.config(command=txt.yview); txt.config(state='disabled'); return txt
    def display(txt,s): txt.config(state='normal'); txt.delete('1.0','end'); txt.insert('1.0',s); txt.config(state='disabled')
    profile_path=gc.DATA/'setup_profile.json'
    def apply_profile(profile):
        if not isinstance(profile,dict): raise ValueError('Perfil inválido')
        nickname.set(str(profile.get('nickname',''))[:80]); psu.set(str(profile.get('psu',''))[:180])
        entries=profile.get('manual_peripherals',{})
        if not isinstance(entries,dict): raise ValueError('Periféricos inválidos')
        for k,v in manual.items(): v.set(str(entries.get(k,''))[:180])
    def save_profile():
        try:
            profile_path.parent.mkdir(parents=True,exist_ok=True)
            profile_path.write_text(json.dumps({'nickname':nickname.get(),'psu':psu.get(),'manual_peripherals':{k:v.get() for k,v in manual.items() if v.get().strip()}},ensure_ascii=False,indent=2),encoding='utf-8')
            messagebox.showinfo('Perfil','Setup salvo neste PC.')
        except Exception as e: messagebox.showerror('Perfil',str(e))
    def import_profile():
        path=filedialog.askopenfilename(filetypes=[('Perfil JSON','*.json')])
        if path:
            try: apply_profile(json.loads(Path(path).read_text(encoding='utf-8-sig'))); refresh()
            except Exception as e: messagebox.showerror('Perfil',str(e))
    def refresh():
        r=state['report'];
        if r:
            r['nickname']=nickname.get().strip(); r['psu']=psu.get().strip(); r['manual_peripherals']={k:v.get().strip() for k,v in manual.items() if v.get().strip()}; display(out,summary(r)); display(perout,'\n'.join(report_lines(r.get('hardware',{}),r['manual_peripherals'])) or 'Nenhum periférico identificado.'); display(advout,summary(r,full=True))
            if state.get('sync_resolution'): state['sync_resolution']()
    def busy(on):
        for w in (scan,bench): w.config(state='disabled' if on else 'normal')
        cancel.config(state='normal' if on else 'disabled')
        for w in (save,copy,game): w.config(state='normal' if not on and state['report'] else 'disabled')
    def start(only):
        if state.get('game_busy'): messagebox.showwarning('Captura','Encerre a captura de jogo primeiro.'); return
        if not nickname.get().strip(): messagebox.showwarning('Nickname','Informe seu nickname.'); return
        if not only and not messagebox.askyesno('Benchmark real','O teste usa CPU e GPU intensamente por alguns segundos. Feche jogos, use energia da tomada e confira a refrigeração. Não altera clocks nem configurações. Iniciar?'): return
        state['previous_report']=state.get('report'); state['runid']+=1; rid=state['runid']; state['report']=None; progress.set(0); busy(True); display(out,'Executando...'); status.set('Iniciando...')
        cmd=([sys.executable] if getattr(sys,'frozen',False) else [sys.executable,str(Path(__file__).resolve())])+['--worker']+(['--inventory'] if only else [])
        try: p=subprocess.Popen(cmd,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,encoding='utf-8',errors='replace',creationflags=CREATE_NO_WINDOW,bufsize=1); state['process']=p
        except Exception as e: busy(False); status.set(str(e)); return
        def read():
            try:
                for line in p.stdout:
                    try: events.put((rid,json.loads(line)))
                    except ValueError: pass
            finally: events.put((rid,{'kind':'exit','code':p.wait()}))
        threading.Thread(target=read,daemon=True).start()
        def watchdog():
            if state['runid']==rid and p.poll() is None:
                p.kill(); events.put((rid,{'kind':'timeout'}))
        root.after(300000,watchdog)
    def stop():
        p=state['process']; state['runid']+=1
        if p and p.poll() is None: p.kill()
        state['process']=None; busy(False); status.set('Cancelado. Nenhum resultado de teste parcial foi salvo.')
    def poll():
        while True:
            try: rid,msg=events.get_nowait()
            except queue.Empty: break
            if rid!=state['runid']: continue
            kind=msg.get('kind')
            if kind=='progress': status.set(msg['message']); progress.set(msg['percent'])
            elif kind=='inventory': display(out,summary({'hardware':msg['hardware'],'nickname':nickname.get(),'psu':psu.get()}))
            elif kind=='result':
                new=msg['report']; old=state.pop('previous_report',None) or {}; h=new.get('hardware',{}); oh=old.get('hardware',{})
                if h.get('cpu') and all(h.get(k)==oh.get(k) for k in ('cpu','gpu','board','ram')) and old.get('nickname','').casefold()==nickname.get().strip().casefold():
                    for key in ('real_game_tests','game_tests'):
                        if key in old: new[key]=old[key]
                state['report']=new; refresh(); progress.set(100); status.set('Concluído. Confira a GPU testada e exporte o relatório.'); busy(False)
            elif kind=='timeout': status.set('Limite de execução atingido. Teste encerrado.'); busy(False)
            elif kind=='exit':
                state['process']=None; busy(False)
                if not state['report']: status.set(f'Teste interrompido (código {msg.get("code")}).')
        root.after(100,poll)
    def export():
        refresh(); r=state['report']; name=re.sub(r'[^\w-]+','_',nickname.get().strip()) or 'PC'; path=filedialog.asksaveasfilename(defaultextension='.json',initialfile=f'HA_{name}.json',filetypes=[('Relatório JSON','*.json')]);
        if path:
            try:
                Path(path).write_text(json.dumps(r,ensure_ascii=False,indent=2,allow_nan=False),encoding='utf-8'); Path(path).with_suffix('.txt').write_text(summary(r),encoding='utf-8'); Path(path).with_name(Path(path).stem+'_inventario.txt').write_text(summary(r,full=True),encoding='utf-8'); messagebox.showinfo('Exportado','JSON, TXT para Discord e TXT de inventário completo salvos na mesma pasta.')
            except Exception as e: messagebox.showerror('Erro',str(e))
    def clipboard(s): root.clipboard_clear(); root.clipboard_append(s); status.set('Copiado para a área de transferência.')
    def add_game():
        p=filedialog.askopenfilename(filetypes=[('Captura CSV','*.csv')]);
        if not p: return
        profile=simpledialog.askstring('Perfil padronizado','Jogo / mapa / cenário / resolução / preset (idêntico entre membros):',parent=root)
        if not profile: return
        proc=simpledialog.askstring('Filtro opcional','Nome do processo do jogo (opcional):',parent=root)
        try:
            x=import_frames(p,profile,proc or ''); state['report'].setdefault('game_tests',[]).append(x); refresh(); status.set('Captura real importada. Não altera o ranking sintético.')
        except Exception as e: messagebox.showerror('CSV inválido',str(e))
    scan=ttk.Button(actions,text='Detectar PC',command=lambda:start(True)); scan.pack(side='left',padx=(0,6)); bench=ttk.Button(actions,text='▶ Benchmark gamer',style='Accent.TButton',command=lambda:start(False)); bench.pack(side='left',padx=6); cancel=ttk.Button(actions,text='Cancelar',command=stop); cancel.pack(side='left',padx=6)
    save=ttk.Button(actions,text='Exportar JSON + TXT',command=export); save.pack(side='left',padx=6); copy=ttk.Button(actions,text='Copiar Discord',command=lambda:(refresh(),clipboard(summary(state['report'])))); copy.pack(side='left',padx=6)
    game=ttk.Button(test,text='Importar FPS real de jogo (CSV PresentMon / frametimes)',command=add_game); game.pack(anchor='w',pady=(0,8)); ttk.Progressbar(test,variable=progress,maximum=100).pack(fill='x',pady=(0,6)); ttk.Label(test,textvariable=status,wraplength=850).pack(anchor='w',pady=(0,6)); out=text_area(test)
    ttk.Label(setup,text='PERIFÉRICOS • GAMING SETUP',font=('Segoe UI',14,'bold')).pack(anchor='w',pady=(0,6))
    ttk.Label(setup,text='Confira os nomes detectados abaixo. Preencha os modelos comerciais que o Windows não identifica; os dados manuais são marcados no relatório.',wraplength=900).pack(anchor='w',pady=(0,8))
    form=ttk.Frame(setup); form.pack(fill='x',pady=(0,10)); form.columnconfigure(1,weight=1); form.columnconfigure(3,weight=1)
    for i,(key,var) in enumerate(manual.items()):
        col=(i%2)*2; row=i//2; ttk.Label(form,text=key).grid(row=row,column=col,sticky='w',padx=(0,8),pady=3); ttk.Entry(form,textvariable=var).grid(row=row,column=col+1,sticky='ew',padx=(0,16),pady=3)
    ttk.Label(setup,text='Fonte: use o campo na aba Meu PC. Mousepad, gabinete e cooler passivo exigem preenchimento manual.',wraplength=900).pack(anchor='w',pady=(0,6))
    perout=text_area(setup); display(perout,'Execute Detectar PC para listar os periféricos. Confira antes de compartilhar: nomes de dispositivos podem ter sido personalizados no Windows.')
    ttk.Button(setup,text='Copiar inventário completo',command=lambda:(refresh(),clipboard(summary(state['report'],full=True))) if state['report'] else messagebox.showinfo('Inventário','Execute Detectar PC primeiro.')).pack(anchor='w',pady=(8,0))
    ttk.Label(advanced,text='INVENTÁRIO AVANÇADO • Interfaces e diagnóstico',font=('Segoe UI',14,'bold')).pack(anchor='w',pady=6)
    advout=text_area(advanced); display(advout,'Execute Detectar PC para consultar o inventário técnico.')
    setup_buttons=ttk.Frame(setup); setup_buttons.pack(fill='x',pady=4)
    ttk.Button(setup_buttons,text='Salvar meu setup neste PC',command=save_profile).pack(side='left',padx=4)
    ttk.Button(setup_buttons,text='Importar perfil JSON',command=import_profile).pack(side='left',padx=4)
    display(out,'01  Informe seu nickname e, se souber, o modelo da fonte.\n02  Clique em Detectar PC ou Benchmark gamer.\n03  Confira se a GPU testada é a dedicada.\n04  Exporte o JSON e envie ao administrador.\n\nNenhuma informação é enviada automaticamente. Não coletamos serial, endereço IP ou nome do Windows.'); busy(False)
    controls=ttk.Frame(leaderboard); controls.pack(fill='x',pady=(0,10)); desc=tk.StringVar(value='Pontuação relativa aos relatórios carregados. Não é FPS real de jogo.')
    cols=('place','name','score','gpu','single','multi'); tree=ttk.Treeview(leaderboard,columns=cols,show='headings',height=12)
    for col,title,width in zip(cols,('TOP','Nickname','HPS / 10k','GPU FPS sint.','CPU single','CPU multi'),(60,190,125,140,125,125)): tree.heading(col,text=title); tree.column(col,width=width,anchor='center')
    def redraw():
        for i in tree.get_children(): tree.delete(i)
        reports=list(state['reports'].values()); rows=ranking(reports,mode.get()); lines=['# 🏆・HALL OF HARDWARE',f'**Ranking {mode.get().upper()} • {PROTOCOL}**','Pontuação relativa à melhor marca de cada métrica. Testes sintéticos; não representa FPS de jogos.','']
        for i,(r,score) in enumerate(rows,1):
            tree.insert('','end',values=(i,r['nickname'],score,f"{r['gpu']['fps_avg']:.1f}",f"{r['cpu']['single_ops_s']:.1f}",f"{r['cpu']['multi_ops_s']:.1f}")); lines.extend([f"**#{i} • {clean(r['nickname'])} | {score:,} HPS**".replace(',','.'),f"GPU testada: {clean(r['gpu']['renderer'])}",''])
        for r in reports:
            if not valid(r): tree.insert('','end',values=('—',r['nickname'],'Incompleto','—','—','—'))
        desc.set(f'{len(rows)} comparáveis / {len(reports)} relatórios • pesos: '+('GPU 65%, CPU single 25%, CPU multi 10%' if mode.get()=='geral' else 'GPU 35%, CPU single 50%, CPU multi 15%')+' • notas relativas ao grupo.')
        state['ranktext']='\n'.join(lines); display(rankout,state['ranktext'])
    def load_reports():
        paths=filedialog.askopenfilenames(filetypes=[('Relatórios JSON','*.json')]); failures=[]
        for p in paths:
            try:
                r=json.loads(Path(p).read_text(encoding='utf-8-sig')); name=r.get('nickname','').strip()
                if not name or not isinstance(r.get('hardware'),dict): raise ValueError('Relatório inválido')
                state['reports'][name.casefold()]=r
            except Exception as e: failures.append(Path(p).name+': '+str(e))
        redraw()
        if failures: messagebox.showwarning('Arquivos ignorados','\n'.join(failures))
    ttk.Button(controls,text='Importar relatórios JSON',command=load_reports,style='Accent.TButton').pack(side='left'); ttk.Label(controls,text='Perfil:').pack(side='left',padx=(12,4)); combo=ttk.Combobox(controls,textvariable=mode,values=['geral','competitivo'],state='readonly',width=15); combo.pack(side='left'); combo.bind('<<ComboboxSelected>>',lambda _:redraw()); ttk.Button(controls,text='Limpar',command=lambda:(state['reports'].clear(),redraw())).pack(side='left',padx=8); ttk.Button(controls,text='Copiar ranking Discord',command=lambda:clipboard(state['ranktext'])).pack(side='left')
    ttk.Label(leaderboard,textvariable=desc,wraplength=930).pack(anchor='w',pady=4); tree.pack(fill='x',pady=8); rankout=text_area(leaderboard); redraw()
    from game_ui import add_tab
    game_close=add_tab(root,tabs,state,nickname,refresh,clipboard,lambda:state['process'] is not None)
    ttk.Button(controls,text='Ranking FPS real',command=lambda:(state.update(ranktext=gc.render_rank(list(state['reports'].values()))),display(rankout,state['ranktext']))).pack(side='left',padx=4)
    nickname.trace_add('write',lambda *_:refresh()); psu.trace_add('write',lambda *_:refresh())
    for var in manual.values(): var.trace_add('write',lambda *_:refresh())
    if profile_path.is_file():
        try: apply_profile(json.loads(profile_path.read_text(encoding='utf-8')))
        except Exception as e: status.set('Perfil local não restaurado: '+str(e))
    root.protocol('WM_DELETE_WINDOW',lambda:(game_close(),stop(),root.destroy())); root.after(100,poll); root.mainloop()

if __name__=='__main__':
    if '--self-test' in sys.argv:
        import psutil, moderngl, glcontext, tkinter
        assert gc.stats([2.0]*500)['fps_avg']==500
        if getattr(sys,'frozen',False): assert gc.tool_path().is_file()
        print('Hardware Arena self-test OK',flush=True)
    elif '--capture-worker' in sys.argv:
        from capture_runtime import worker as capture_worker
        try: sys.exit(capture_worker(*sys.argv[2:]))
        except Exception as exc:
            print('Capture worker:',exc,file=sys.stderr,flush=True)
            sys.exit(2)
    elif '--worker' in sys.argv: worker()
    else: gui()
