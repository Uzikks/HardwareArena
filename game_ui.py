import game_capture as gc
import telemetry
from peripherals import primary_resolution, display_modes
import threading, queue, json, ctypes, sys
from pathlib import Path

def add_tab(root,tabs,state,nickname,refresh,clipboard,synthetic_busy):
    import tkinter as tk
    from tkinter import ttk,messagebox
    tab=ttk.Frame(tabs,padding=12); tabs.insert(1,tab,text='FPS real • Jogos')
    game=tk.StringVar(value='Automático'); mode=tk.StringVar(value='Deathmatch'); mapname=tk.StringVar(value='Haven'); duration=tk.StringVar(value='180'); resolution=tk.StringVar(value=''); auto_resolution=tk.BooleanVar(value=True); desktop_text=tk.StringVar(value='Detecte o PC para obter a resolução do Windows.'); preset=tk.StringVar(value='Low / FPS ilimitado / VSync off'); confirm=tk.BooleanVar(); status=tk.StringVar(value='Abra o jogo, entre na partida e confirme as configurações.'); ev=queue.Queue(); cancel=threading.Event(); active={'thread':None,'report':None}; history=gc.DATA/'history'; history.mkdir(parents=True,exist_ok=True)
    ttk.Label(tab,text='REAL GAME BENCHMARK',font=('Segoe UI',17,'bold')).pack(anchor='w'); ttk.Label(tab,text='Captura externa ETW. Mapa e gráficos declarados pelo jogador. Sem injeção.',wraplength=850).pack(anchor='w',pady=5)
    form=ttk.Frame(tab); form.pack(fill='x',pady=8)
    for i,(label,var,values) in enumerate([('Jogo',game,['Automático']+list(gc.GAMES)),('Modo',mode,['Deathmatch','Personalizada','Partida normal','Treinamento']),('Mapa',mapname,None),('Duração (s)',duration,['60','120','180','300']),('Resolução declarada',resolution,['1920x1080','2560x1440','3840x2160']),('Preset declarado',preset,['Low / FPS ilimitado / VSync off','High / FPS ilimitado / VSync off','Outro'])]):
        ttk.Label(form,text=label).grid(row=i,column=0,sticky='w',pady=3); w=ttk.Combobox(form,textvariable=var,values=values,state='normal' if var is resolution else 'readonly',width=37) if values else ttk.Entry(form,textvariable=var,width=40); w.grid(row=i,column=1,sticky='w',padx=8,pady=3)
    def sync_resolution(live=False):
        h=(state.get('report') or {}).get('hardware',{}); p=h.get('peripherals',{})
        if live:
            try: p={'display_modes':display_modes()}
            except Exception: pass
        detected=primary_resolution(p)
        desktop_text.set('Windows: '+(detected or 'não identificado')+' • confirme a resolução real do jogo.')
        if auto_resolution.get() and detected and resolution.get()!=detected:
            resolution.set(detected); confirm.set(False)
    state['sync_resolution']=sync_resolution
    ttk.Checkbutton(tab,text='Sugerir resolução do monitor principal automaticamente',variable=auto_resolution,command=lambda:sync_resolution(True)).pack(anchor='w')
    ttk.Label(tab,textvariable=desktop_text,wraplength=850).pack(anchor='w')
    ttk.Button(tab,text='Atualizar resolução Windows',command=lambda:sync_resolution(True)).pack(anchor='w')
    ttk.Checkbutton(tab,text='Confirmo o mapa, modo e configurações; estou dentro da partida, não no menu.',variable=confirm).pack(anchor='w')
    controls=ttk.Frame(tab); controls.pack(fill='x',pady=8)
    ttk.Label(tab,textvariable=status,wraplength=900).pack(anchor='w')
    live_text=tk.StringVar(value='FPS atual: —   |   FPS médio: —   |   Frames: —')
    focus_text=tk.StringVar(value='Foco: aguardando captura')
    ttk.Label(tab,textvariable=live_text,font=('Segoe UI',16,'bold')).pack(anchor='w',pady=(4,0))
    ttk.Label(tab,textvariable=focus_text,wraplength=900).pack(anchor='w')
    output=tk.Text(tab,height=12,bg='#1c2230',fg='#e6eaf4',wrap='word'); output.pack(fill='both',expand=True,pady=6)
    def show(s): output.config(state='normal'); output.delete('1.0','end'); output.insert('end',s); output.config(state='disabled')
    def history_key():
        import hashlib
        return history/(hashlib.sha256(nickname.get().strip().casefold().encode()).hexdigest()+'.json')
    def restore():
        if state.get('game_busy') or not state.get('report') or not nickname.get().strip(): return
        p=history_key()
        if p.exists():
            try:
                old=json.loads(p.read_text(encoding='utf-8')); r=state['report']; h=r.get('hardware',{}); oldh=old.get('hardware',{})
                keys=('cpu','gpu','board','ram');
                if all(h.get(k)==oldh.get(k) for k in keys):
                    r['real_game_tests']=old.get('real_game_tests',[]); refresh(); show(gc.render_rank([r])); status.set('Histórico restaurado para hardware correspondente.')
                else: status.set('Hardware mudou: histórico anterior não combinado.')
            except Exception as e: status.set('Erro histórico: '+str(e))
    def start():
        if state.get('game_busy') or synthetic_busy(): return
        if not state.get('report') or not nickname.get().strip(): status.set('Detecte o PC e informe o nickname primeiro.'); return
        if auto_resolution.get(): sync_resolution(True)
        if not gc.valid_resolution(resolution.get()): status.set('Informe a resolução real do jogo no formato 2560x1440.'); return
        if not confirm.get() or not mapname.get().strip(): status.set('Confirme o mapa e configurações primeiro.'); return
        try: selected=gc.detect_game() if game.get()=='Automático' else game.get()
        except Exception as e: status.set(str(e)); return
        live_text.set('FPS atual: —   |   FPS médio: —   |   Frames: 0'); focus_text.set('Foco: aguardando captura')
        profile=dict(game=selected,mode=mode.get(),map=mapname.get().strip()[:60],duration_target_s=int(duration.get()),resolution=resolution.get().lower().strip(),resolution_source='desktop sugerido; jogo confirmado pelo usuário' if auto_resolution.get() else 'declarada pelo usuário',preset=preset.get(),confirmed_settings=True)
        active['report']=state['report']; active['path']=history_key(); cancel.clear(); state['game_busy']=True; startbtn.config(state='disabled'); restorebtn.config(state='disabled'); stopbtn.config(state='normal')
        def run():
            try: ev.put(('result',gc.capture(profile,cancel,lambda s:ev.put(('status',s)),lambda x:ev.put(('live',x)))))
            except Exception as e: ev.put(('error',str(e)))
        active['thread']=threading.Thread(target=run,daemon=True); active['thread'].start()
    def poll():
        while True:
            try: kind,val=ev.get_nowait()
            except queue.Empty: break
            if kind=='status': status.set(val); continue
            if kind=='live':
                fmt=lambda x: '—' if x is None else f'{x:.1f}'
                live_text.set(f"FPS atual: {fmt(val['fps_current'])}   |   FPS médio: {fmt(val['fps_avg'])}   |   Frames: {val['frames']:,}")
                focus_text.set(f"{'JOGO EM FOCO' if val['focused'] else 'ATENÇÃO: JOGO FORA DE FOCO'} | {val['foreground_ratio']:.1%} em foco | perdas: {val['focus_losses']} | PID {val['pid']}")
                continue
            state['game_busy']=False; startbtn.config(state='normal'); restorebtn.config(state='normal'); stopbtn.config(state='disabled')
            if kind=='error': status.set(val); focus_text.set('Captura não concluída.'); continue
            live_text.set(f"FPS médio final: {val['fps_avg']:.1f}   |   Frames: {val['frames']:,}"); focus_text.set(f"Foco: {val['foreground_ratio']:.1%} | perdas: {val['focus_losses']} | tempo não observado: {val['focus_unknown_s']:.1f}s")
            r=active['report']; r.setdefault('real_game_tests',[]).append(val)
            try: active['path'].write_text(json.dumps(r,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')
            except Exception as e: status.set('Falha ao salvar histórico: '+str(e))
            else: status.set('Captura concluída. '+('Elegível para ranking após 3 testes.' if gc.eligible(val) else 'Não comparável; confira duração, foco e protocolo.'))
            refresh(); show(f"{val['fps_avg']:.2f} FPS médio | 1% low {val['fps_1pct_low']:.2f} | 0.1% low {val['fps_01pct_low']:.2f}\nFoco: {val['foreground_ratio']:.1%} | perdas: {val['focus_losses']} | {val['duration_s']:.1f}s | stutters: {val['stutters']}\n\n"+"\n".join(telemetry.report_lines(val.get('telemetry',{}),val.get('diagnostics',[])))+"\n\n"+gc.render_rank([r]))
        root.after(150,poll)
    startbtn=ttk.Button(controls,text='Iniciar captura (5s de espera)',command=start,style='Accent.TButton'); startbtn.pack(side='left'); stopbtn=ttk.Button(controls,text='Cancelar',command=cancel.set,state='disabled'); stopbtn.pack(side='left',padx=5); restorebtn=ttk.Button(controls,text='Restaurar histórico',command=restore); restorebtn.pack(side='left',padx=5)
    # Register a single global hotkey without a keyboard hook. Do not read game memory.
    registered=False
    if sys.platform=='win32':
        from ctypes import wintypes
        u=ctypes.windll.user32; registered=bool(u.RegisterHotKey(None,0x4841,0x4000,0x78))
        def hotkey():
            msg=wintypes.MSG()
            while u.PeekMessageW(ctypes.byref(msg),None,0x0312,0x0312,1):
                if msg.wParam==0x4841: start()
            root.after(100,hotkey)
        if registered: root.after(100,hotkey); ttk.Label(controls,text='F9 global ativo').pack(side='left')
    show('1. Detecte o PC. 2. Abra o jogo. 3. Selecione o perfil. 4. F9 ou Iniciar.\nPara ranking: mesma resolução, Low, VSync off, FPS ilimitado, Deathmatch, 180s, três capturas distintas no mesmo mapa. Configurações não verificadas automaticamente. Perda de foco invalida o ranking; FPS ao vivo depende da liberação das linhas CSV pelo PresentMon. Autorize o UAC, se solicitado, e volte ao jogo durante a contagem.')
    root.after(150,poll)
    def close():
        cancel.set()
        if registered: u.UnregisterHotKey(None,0x4841)
        if active['thread'] and active['thread'].is_alive(): active['thread'].join(7)
    return close
