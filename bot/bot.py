"""Optional Discord bot. Only approved reports count. Token stays on host."""
import os, sys, json, sqlite3, math
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent))
import game_capture as gc
import discord
from discord import app_commands
TOKEN=os.environ.get('DISCORD_BOT_TOKEN'); GUILD=int(os.environ.get('DISCORD_GUILD_ID','0'))
if not TOKEN or not GUILD: raise SystemExit('Configure DISCORD_BOT_TOKEN e DISCORD_GUILD_ID.')
db=sqlite3.connect(Path(__file__).with_name('ranking.sqlite3'))
db.execute('create table if not exists reports(id integer primary key, user_id text, name text, data text, approved integer default 0)'); db.commit()
class Client(discord.Client):
 async def setup_hook(self): await tree.sync(guild=discord.Object(id=GUILD))
client=Client(intents=discord.Intents.default()); tree=app_commands.CommandTree(client); guild=discord.Object(id=GUILD)
def reports():
 rows=db.execute('select data from reports where approved=1 and id in (select max(id) from reports where approved=1 group by user_id)').fetchall()
 return [json.loads(r[0]) for r in rows]
@tree.command(name='benchmark',description='Enviar relatório JSON para aprovação',guild=guild)
async def benchmark(i:discord.Interaction, arquivo:discord.Attachment):
 await i.response.defer(ephemeral=True)
 try:
  if not arquivo.filename.lower().endswith('.json') or arquivo.size>2_000_000: raise ValueError('Envie JSON de até 2 MB.')
  r=json.loads(await arquivo.read(),parse_constant=lambda _: (_ for _ in ()).throw(ValueError('Número inválido')))
  tests=r.get('real_game_tests',[])
  if not isinstance(tests,list) or len(tests)>100 or not all(isinstance(t,dict) for t in tests): raise ValueError('Testes inválidos.')
  valid=[{k:t[k] for k in ('protocol','source','game','process','mode','map','resolution','preset','duration_target_s','confirmed_settings','fps_avg','fps_1pct_low','fps_01pct_low','duration_s','foreground_ratio','focus_losses','focus_sampled_s','focus_unknown_s','frames','raw_sha256')} for t in tests if gc.eligible(t) and len(t['map'])<=60]
  r={'nickname':i.user.display_name[:40], 'real_game_tests':valid}
  if not gc.rankings([r]): raise ValueError('São necessárias três capturas válidas por perfil.')
  cur=db.execute('insert into reports(user_id,name,data) values(?,?,?)',(str(i.user.id),r['nickname'],json.dumps(r))); db.commit()
  await i.followup.send(f'Relatório #{cur.lastrowid} recebido. Aguarda aprovação.',ephemeral=True)
 except Exception as e: await i.followup.send('Relatório rejeitado: '+str(e)[:250],ephemeral=True)
@tree.command(name='pendentes',description='Listar relatórios pendentes',guild=guild)
@app_commands.checks.has_permissions(manage_guild=True)
async def pendentes(i:discord.Interaction):
 rows=db.execute('select id,name from reports where approved=0 order by id desc limit 30').fetchall()
 await i.response.send_message('\n'.join(f'#{n}: {discord.utils.escape_markdown(name)}' for n,name in rows) or 'Nenhum pendente.',ephemeral=True,allowed_mentions=discord.AllowedMentions.none())
@tree.command(name='aprovar',description='Aprovar relatório revisado',guild=guild)
@app_commands.checks.has_permissions(manage_guild=True)
async def aprovar(i:discord.Interaction, id:int):
 c=db.execute('update reports set approved=1 where id=?',(id,)); db.commit(); await i.response.send_message('Aprovado.' if c.rowcount else 'Não encontrado.',ephemeral=True)
@tree.command(name='ranking',description='Ranking gamer por perfil',guild=guild)
async def ranking(i:discord.Interaction):
 text=gc.render_rank(reports()); await i.response.send_message('```text\n'+text[:1850].replace('`','')+'\n```',allowed_mentions=discord.AllowedMentions.none())
client.run(TOKEN)
