import unittest
import telemetry as t
class Telemetry(unittest.TestCase):
 def test_missing(self):
  self.assertEqual(t.parse_wddm({},1),{})
  self.assertEqual(t.parse_nvidia('GPU, N/A, N/A, N/A, N/A, N/A, N/A, N/A'),[])
  result=t.summarize([],[])
  self.assertEqual(result['metrics'],{})
  self.assertIn('sem leitura',t.diagnose(result,{'foreground_ratio':1})[0]['title'])
 def test_wddm(self):
  data={'engines':[{'Name':'pid_42_luid_a_phys_0_eng_0_engtype_3D','UtilizationPercentage':60},{'Name':'pid_11_luid_a_phys_0_eng_0_engtype_3D','UtilizationPercentage':20},{'Name':'pid_42_luid_a_phys_0_eng_1_engtype_Copy','UtilizationPercentage':10}], 'memory':[{'Name':'pid_42_luid_a_phys_0','DedicatedUsage':1048576}]}
  a=t.parse_wddm(data,42); self.assertEqual(a['gpu_game_busiest_engine_pct'],60); self.assertEqual(a['gpu_system_busiest_engine_pct'],80); self.assertEqual(a['gpu_game_dedicated_mib'],1)
 def test_nvidia(self):
  r=t.parse_nvidia('RTX 4070 Ti, 45, 61, 4000, 12282, 150, 2400, N/A')[0]; self.assertEqual(r['gpu_temp_c'],61); self.assertNotIn('gpu_mem_clock_mhz',r)
 def test_diagnosis(self):
  s=[{'foreground':True,'cpu_hottest_logical_pct':95,'ram_used_pct':91,'ram_available_mib':1000}]*8
  g=[{'foreground':True,'gpu_game_busiest_engine_pct':30,'gpu_system_busiest_engine_pct':40}]*8
  t1=t.summarize(s,g); titles=[x['title'] for x in t.diagnose(t1,{'foreground_ratio':1,'stutters':2})]; self.assertIn('Possível limite de CPU ou engine',titles); self.assertIn('Pressão de memória RAM',titles)
  self.assertNotIn('Possível limite de CPU ou engine',[x['title'] for x in t.diagnose(t1,{'foreground_ratio':.5})])
 def test_out_of_focus(self):
  s=t.summarize([{'foreground':False,'cpu_total_pct':99},{'foreground':True,'cpu_total_pct':10}],[]); self.assertEqual(s['metrics']['cpu_total_pct']['mean'],10)
if __name__=='__main__': unittest.main()
