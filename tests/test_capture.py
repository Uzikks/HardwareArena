import unittest,tempfile,csv
from pathlib import Path
import game_capture as g
class TestCapture(unittest.TestCase):
 def test_stats(self):
  s=g.stats([2.0]*90000); self.assertEqual(s['fps_avg'],500); self.assertEqual(s['duration_s'],180)
 def test_parse(self):
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'a.csv'; p.write_text('Application,ProcessID,SwapChainAddress,MsBetweenPresents\n'+'cs2.exe,42,0x1,2.0\n'*500); self.assertEqual(g.parse_capture(p,'cs2.exe')['fps_avg'],500)
 def test_rank(self):
  x=dict(protocol=g.PROTOCOL,source='PresentMon ETW',game='Valorant',process=g.GAMES['Valorant'],mode='Deathmatch',map='Haven',resolution='1920x1080',preset='Low / FPS ilimitado / VSync off',duration_target_s=180,confirmed_settings=True,fps_avg=500,fps_1pct_low=300,fps_01pct_low=150,duration_s=180,foreground_ratio=1,focus_losses=0,focus_sampled_s=180,focus_unknown_s=0,frames=90000)
  r={'nickname':'test','real_game_tests':[dict(x,raw_sha256=str(i)*64) for i in range(3)]}; self.assertTrue(g.eligible(r['real_game_tests'][0])); self.assertEqual(next(iter(g.rankings([r]).values()))[0][1],10000)
if __name__=='__main__': unittest.main()
