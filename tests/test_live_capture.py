import tempfile, unittest
from pathlib import Path
from unittest.mock import patch
import game_capture as g
from capture_runtime import LiveFrames, FocusTracker

HEADER='Application,ProcessID,SwapChainAddress,MsBetweenPresents\n'
class LiveCaptureTests(unittest.TestCase):
    def test_partial_csv_and_pid(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'frames.csv'; reader=LiveFrames(42)
            self.assertIsNone(reader.read(p)['fps_current'])
            p.write_text(HEADER+'cs2.exe,42,1,2.0\ncs2.exe,42,1,')
            self.assertEqual(reader.read(p)['frames'],1)
            with p.open('a') as f: f.write('4.0\ncs2.exe,99,1,1.0\n')
            a=reader.read(p); self.assertEqual(a['frames'],2); self.assertAlmostEqual(a['fps_avg'],1000/3)
            self.assertEqual(reader.read(p)['frames'],2)
    def test_primary_swapchain_and_window(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'frames.csv'; reader=LiveFrames(42)
            p.write_text(HEADER+'cs2.exe,42,1,2.0\n'*1000+'cs2.exe,42,2,50.0\n'*2)
            a=reader.read(p); self.assertEqual(a['frames'],1000); self.assertEqual(a['fps_current'],500)
            with p.open('a') as f: f.write('cs2.exe,42,1,4.0\n'*250)
            a=reader.read(p); self.assertEqual(a['frames'],1250); self.assertEqual(a['fps_current'],250); self.assertAlmostEqual(a['fps_avg'],1250/3)
    def test_focus_loss_and_recovery(self):
        f=FocusTracker(0,42,42)
        f.sample(.25,42); f.sample(.5,99); f.sample(.75,99); f.sample(1,42); f.sample(1.25,42)
        a=f.result(); self.assertEqual(a['focus_losses'],1); self.assertAlmostEqual(a['foreground_ratio'],.6); self.assertAlmostEqual(a['max_focus_loss_s'],.5)
    def test_focus_unobserved(self):
        f=FocusTracker(0,42,42); f.sample(3,42)
        self.assertEqual(f.result()['focus_unknown_s'],2.5); self.assertAlmostEqual(f.result()['foreground_ratio'],1/6)
    def test_auto_detect(self):
        with patch.object(g,'foreground_pid',return_value=42), patch.object(g,'game_pids',side_effect=lambda exe:{42} if exe=='cs2.exe' else {11} if exe==g.GAMES['Valorant'] else set()):
            self.assertEqual(g.detect_game(),'CS2')
    def test_rank_rejects_focus_loss(self):
        x=dict(protocol=g.PROTOCOL,source='PresentMon ETW',game='Valorant',process=g.GAMES['Valorant'],mode='Deathmatch',map='Haven',resolution='1920x1080',preset='Low / FPS ilimitado / VSync off',duration_target_s=180,confirmed_settings=True,fps_avg=500,fps_1pct_low=300,fps_01pct_low=150,duration_s=180,foreground_ratio=.99,focus_losses=0,focus_sampled_s=180,focus_unknown_s=0,frames=90000,raw_sha256='a'*64)
        self.assertTrue(g.eligible(x)); self.assertFalse(g.eligible(dict(x,focus_losses=1))); self.assertFalse(g.eligible(dict(x,focus_unknown_s=3))); self.assertFalse(g.eligible(dict(x,focus_sampled_s=120)))
    def test_parser_expected_pid(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'frames.csv'; p.write_text(HEADER+'cs2.exe,42,1,2.0\n'*400+'cs2.exe,99,1,1.0\n'*600)
            self.assertEqual(g.parse_capture(p,'cs2.exe',42)['fps_avg'],500)
