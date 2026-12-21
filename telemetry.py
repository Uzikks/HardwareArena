"""Read-only, sampled telemetry. Missing/denied readings remain absent, never zero-filled."""
import csv, json, math, os, re, shutil, statistics, subprocess, threading, time
from collections import defaultdict
from pathlib import Path

NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)
VERSION='HA-TELEMETRY-1'

def number(x,lo=0,hi=1e15):
    try: v=float(x)
    except (TypeError,ValueError): return None
    return v if math.isfinite(v) and lo<=v<=hi else None

def add(row,k,v,lo=0,hi=1e15):
    v=number(v,lo,hi)
    if v is not None: row[k]=round(v,3)

def parse_wddm(data,pid):
    # Per engine, not sum of unlike engines. Sum across processes only on same engine.
    all_eng=defaultdict(float); own=defaultdict(float); out={}
    for e in data.get('engines') or []:
        m=re.fullmatch(r'pid_(\d+)_(.+)',str(e.get('Name','')),re.I); v=number(e.get('UtilizationPercentage'),0,100)
        if not m or v is None: continue
        key=m[2]; all_eng[key]+=v
        if int(m[1])==pid: own[key]+=v
    if all_eng: add(out,'gpu_system_busiest_engine_pct',min(100,max(all_eng.values())),0,100)
    if own:
        add(out,'gpu_game_busiest_engine_pct',min(100,max(own.values())),0,100)
        # Number of adapter LUIDs used: avoid diagnosing a specific GPU on ambiguous systems.
        adapters={k.split('_phys_')[0] for k in own}; out['gpu_game_adapter_count']=len(adapters)
    mem=[]
    for e in data.get('memory') or []:
        if str(e.get('Name','')).lower().startswith(f'pid_{pid}_'):
            v=number(e.get('DedicatedUsage'))
            if v is not None: mem.append(v)
    if mem: add(out,'gpu_game_dedicated_mib',sum(mem)/1048576)
    return out

def parse_nvidia(s):
    fields=[('gpu_util_pct',0,100),('gpu_temp_c',-20,130),('gpu_vram_used_mib',0,1e7),('gpu_vram_total_mib',1,1e7),('gpu_power_w',0,3000),('gpu_clock_mhz',0,10000),('gpu_mem_clock_mhz',0,30000)]
    rows=[]
    for line in csv.reader(s.splitlines(),skipinitialspace=True):
        if len(line)!=8: continue
        r={'name':line[0].strip()[:120]}
        for (k,lo,hi),v in zip(fields,line[1:]): add(r,k,v.strip(),lo,hi)
        if len(r)>1: rows.append(r)
    return rows

PS=r'''$ErrorActionPreference='Stop'
[Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
function Read-Counters($class,$props){try{@(Get-CimInstance -ClassName $class -OperationTimeoutSec 3 -ErrorAction Stop | Select-Object -Property $props)}catch{@()}}
[ordered]@{engines=@(Read-Counters 'Win32_PerfFormattedData_GPUPerformanceCounters_GPUEngine' @('Name','UtilizationPercentage'));memory=@(Read-Counters 'Win32_PerfFormattedData_GPUPerformanceCounters_GPUProcessMemory' @('Name','DedicatedUsage'))} | ConvertTo-Json -Depth 4 -Compress
'''

def run(args,timeout):
    p=subprocess.run(args,capture_output=True,timeout=timeout,creationflags=NO_WINDOW)
    if p.returncode: raise RuntimeError('sensor indisponível')
    return p.stdout.decode('utf-8-sig','replace')

def vendor_sample(pid):
    r={}
    try: r.update(parse_wddm(json.loads(run(['powershell.exe','-NoProfile','-NonInteractive','-Command',PS],8)),pid))
    except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired): pass
    smi=shutil.which('nvidia-smi')
    if not smi:
        p=Path(os.environ.get('SystemRoot','C:/Windows'))/'System32'/'nvidia-smi.exe'; smi=str(p) if p.is_file() else None
    if smi:
        try:
            rows=parse_nvidia(run([smi,'--query-gpu=name,utilization.gpu,temperature.gpu,memory.used,memory.total,power.draw,clocks.current.graphics,clocks.current.memory','--format=csv,noheader,nounits'],3))
            if rows: r['nvidia_adapters']=rows
        except (OSError,ValueError,RuntimeError,subprocess.TimeoutExpired): pass
    return r

class Sampler:
    def __init__(self,pid,foreground):
        self.pid=pid; self.foreground=foreground; self.stop=threading.Event(); self.start_time=time.monotonic(); self.system=[]; self.gpu=[]; self.threads=[]
    def start(self):
        for target in (self._system,self._gpu):
            t=threading.Thread(target=target,daemon=True); self.threads.append(t); t.start()
    def _system(self):
        import psutil
        proc=None
        try: proc=psutil.Process(self.pid); proc.cpu_percent(None)
        except psutil.Error: pass
        psutil.cpu_percent(None,percpu=True); prev_disk=psutil.disk_io_counters(); prev=time.monotonic()
        while not self.stop.wait(1):
            now=time.monotonic(); row={'t_s':round(now-self.start_time,3),'foreground':self.foreground()==self.pid}
            try:
                per=psutil.cpu_percent(None,percpu=True)
                if per: add(row,'cpu_total_pct',statistics.mean(per),0,100); add(row,'cpu_hottest_logical_pct',max(per),0,100)
                ram=psutil.virtual_memory(); add(row,'ram_used_pct',ram.percent,0,100); add(row,'ram_available_mib',ram.available/1048576)
                freq=psutil.cpu_freq()
                if freq: add(row,'cpu_reported_clock_mhz',freq.current,0,15000)
                disk=psutil.disk_io_counters()
                if disk and prev_disk and now>prev:
                    add(row,'disk_read_mib_s',(disk.read_bytes-prev_disk.read_bytes)/1048576/(now-prev)); add(row,'disk_write_mib_s',(disk.write_bytes-prev_disk.write_bytes)/1048576/(now-prev))
                prev_disk=disk; prev=now
            except (psutil.Error,OSError,NotImplementedError): pass
            if proc:
                try:
                    add(row,'game_cpu_pct_total',proc.cpu_percent(None)/(psutil.cpu_count() or 1),0,100); add(row,'game_ram_rss_mib',proc.memory_info().rss/1048576)
                except (psutil.Error,OSError): pass
            self.system.append(row)
    def _gpu(self):
        while not self.stop.is_set():
            t=time.monotonic(); row=vendor_sample(self.pid)
            if not self.stop.is_set() and row: self.gpu.append({'t_s':round(t-self.start_time,3),'sample_end_s':round(time.monotonic()-self.start_time,3),'foreground':self.foreground()==self.pid,**row})
            if self.stop.wait(max(0,5-(time.monotonic()-t))): break
    def finish(self):
        self.stop.set()
        for t in self.threads: t.join(.2)
        return summarize(list(self.system),list(self.gpu))

def summarize(system,gpu):
    agg={}; series=defaultdict(list)
    for rows in (system,gpu):
        for r in rows:
            if r.get('foreground') is not True: continue
            for k,v in r.items():
                if k not in ('t_s','sample_end_s','foreground','gpu_game_adapter_count') and type(v) in (int,float) and math.isfinite(v): series[k].append(v)
    for k,v in series.items(): agg[k]={'mean':round(statistics.mean(v),2),'min':round(min(v),2),'max':round(max(v),2),'samples':len(v)}
    adapters=defaultdict(lambda:defaultdict(list))
    for r in gpu:
        if not r.get('foreground'): continue
        for idx,adapter in enumerate(r.get('nvidia_adapters',[])):
            for k,v in adapter.items():
                if type(v) in (int,float) and math.isfinite(v): adapters[f'{idx}: {adapter["name"]}'][k].append(v)
    nv={name:{k:{'mean':round(statistics.mean(v),2),'max':round(max(v),2),'min':round(min(v),2),'samples':len(v)} for k,v in fields.items()} for name,fields in adapters.items()}
    return {'version':VERSION,'system_samples':len(system),'gpu_samples':len(gpu),'metrics':agg,'nvidia':nv,'system_series':system,'gpu_series':gpu,'limitations':['CPU temperature, CPU power and per-core actual clocks not collected by this backend.','AMD/Intel GPU temperature, clocks and power not collected by this backend.','WDDM GPU counters may be unavailable; NVIDIA adapter metrics are not attributed to the game.','Sampled asynchronously; no frame-level sensor correlation.']}

def diagnose(t,frames):
    m=t.get('metrics',{}); notes=[]
    def mean(k,n=5):
        v=m.get(k,{}); return v.get('mean') if v.get('samples',0)>=n else None
    def note(level,title,evidence): notes.append(dict(level=level,title=title,evidence=evidence))
    g=mean('gpu_game_busiest_engine_pct'); gs=mean('gpu_system_busiest_engine_pct'); c=mean('cpu_hottest_logical_pct'); ram=mean('ram_used_pct'); avail=mean('ram_available_mib')
    if frames.get('foreground_ratio',0)<.95: note('baixa','Captura com perda de foco','Diagnóstico não conclusivo; repita dentro da partida.'); return notes
    if g is None: note('info','GPU do jogo sem leitura suficiente','Contadores WDDM indisponíveis ou menos de 5 amostras; não é possível classificar gargalo gráfico.')
    elif g>=95: note('indício','Possível limite de GPU',f'Média do motor GPU mais ocupado do jogo: {g:.1f}%. Confirme reduzindo resolução/preset em teste separado.')
    elif gs is not None and gs<75 and g<70 and c is not None and c>=85: note('indício','Possível limite de CPU ou engine',f'GPU do jogo {g:.1f}%, GPU sistema {gs:.1f}%, núcleo lógico mais ocupado {c:.1f}%. Cap de FPS, carga de outros processos e engine também podem explicar.')
    elif gs is not None and gs>=90 and g<70: note('indício','Possível concorrência gráfica',f'Motor GPU do sistema {gs:.1f}% vs jogo {g:.1f}%; pode haver outro processo ou outro adaptador ativo.')
    else: note('info','Gargalo inconclusivo','Utilização isolada não determina gargalo; compare capturas controladas com resolução diferente.')
    if ram is not None and avail is not None and ram>=90 and avail<2048: note('indício','Pressão de memória RAM',f'{ram:.1f}% em uso; {avail:.0f} MiB disponíveis em média. Não prova paginação.')
    for name,v in t.get('nvidia',{}).items():
        temp=v.get('gpu_temp_c',{}); used=v.get('gpu_vram_used_mib',{}); cap=v.get('gpu_vram_total_mib',{})
        if temp.get('samples',0)>=5 and temp.get('max',0)>=85: note('atenção','Temperatura GPU elevada',f'{name}: pico {temp["max"]:.1f} °C. Não confirma throttling; limite depende do modelo.')
        if used.get('samples',0)>=5 and cap.get('mean',0)>0 and used['mean']/cap['mean']>=.95: note('indício','VRAM próxima da capacidade',f'{name}: {used["mean"]:.0f}/{cap["mean"]:.0f} MiB usados no adaptador; alocação não prova falta de VRAM.')
    if frames.get('stutters',0)>0: note('info','Picos de frametime',f'{frames["stutters"]} quadros excederam o limiar do protocolo. Causa não identificada automaticamente.')
    return notes

def report_lines(t,notes):
    if not t: return []
    labels={'cpu_total_pct':'CPU total (%)','cpu_hottest_logical_pct':'CPU núcleo lógico mais ocupado (%)','game_cpu_pct_total':'CPU do jogo (% do total)','cpu_reported_clock_mhz':'Clock CPU informado (MHz)','ram_used_pct':'RAM em uso (%)','ram_available_mib':'RAM disponível (MiB)','game_ram_rss_mib':'RAM do jogo RSS (MiB)','gpu_game_busiest_engine_pct':'GPU jogo motor mais ocupado (%)','gpu_system_busiest_engine_pct':'GPU sistema motor mais ocupado (%)','gpu_game_dedicated_mib':'VRAM dedicada jogo (MiB)','disk_read_mib_s':'Disco leitura total (MiB/s)','disk_write_mib_s':'Disco gravação total (MiB/s)'}
    lines=[f'Telemetria: {t.get("system_samples",0)} amostras sistema / {t.get("gpu_samples",0)} GPU; média / pico (em foco)']
    for k,label in labels.items():
        v=t.get('metrics',{}).get(k); lines.append(f'{label}: {v["mean"]:.1f} / {v["max"]:.1f}' if v else label+': indisponível')
    for name,metrics in t.get('nvidia',{}).items():
        lines.append('NVIDIA adaptador (não exclusivo do jogo): '+name)
        for k,v in metrics.items(): lines.append(f'  {k}: {v["mean"]:.1f} / {v["max"]:.1f}')
    lines.append('Temperatura/potência CPU e sensores AMD/Intel de temperatura/potência/clock: não coletados.')
    lines.extend(f'[{n["level"]}] {n["title"]}: {n["evidence"]}' for n in notes)
    return lines
