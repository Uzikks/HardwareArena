import unittest, json
from peripherals import normalize, report_lines, gaming_devices
from arena import summary, GIB

def row(cls,name,vp='',group=''):
    vid,pid=(vp.split(':') if vp else ('',''))
    return {'Class':cls,'Name':name,'VID':vid,'PID':pid,'Group':group,'GroupSource':'container' if group else ''}

class GamingSetup(unittest.TestCase):
    def test_real_report_style(self):
        rows=[row('Mouse','Razer Viper V3 Pro','1532:00C1','device-1'),row('Keyboard','HID Keyboard Device','1532:00C1','device-1'),row('USB','Razer Viper V3 Pro','1532:00C1','device-1'),row('Keyboard','NOCLIP','28E9:31C5','device-2'),row('Mouse','Mouse compatível com HID','28E9:31C5','device-2'),row('USB','NOCLIP','28E9:31C5','device-2'),row('USB','fifine Microphone','3142:A010','device-3'),row('AudioEndpoint','Microfone (16- fifine Microphone)'),row('AudioEndpoint','Microfone (Steam Streaming Microphone)'),row('AudioEndpoint','Alto-falantes (Steam Streaming Microphone)'),row('Camera','Logi C270 HD WebCam','046D:0825','device-4'),row('AudioEndpoint','Microfone (Logi C270 HD WebCam)'),row('HIDClass','AURA LED Controller','0B05:19AF','device-5'),row('Net','Famatech Radmin VPN Ethernet Adapter')]
        p=normalize({'devices':rows},[]); h={'peripherals':p}
        manual={'Mouse':'Razer Viper V3 Pro Gengar Edition','Teclado':'Titorion Noclip','Microfone':'Fifine AM8'}
        report=report_lines(h,manual); full='\n'.join(report_lines(h,manual,True)); clean='\n'.join(report)
        self.assertEqual(sum(x.startswith('Mouse ') for x in report),1)
        self.assertEqual(sum(x.startswith('Teclado ') for x in report),1)
        self.assertEqual(sum(x.startswith('Microfone ') for x in report),1)
        self.assertIn('Logitech C270',clean)
        for name in ('Steam Streaming','Radmin','AURA LED','HID Keyboard'):
            self.assertNotIn(name,clean); self.assertIn(name,full)
    def test_two_identical_physical_devices(self):
        p=normalize({'devices':[row('Mouse','Razer Viper V3 Pro','1532:00C1','device-1'),row('Mouse','Razer Viper V3 Pro','1532:00C1','device-2'),row('Keyboard','HID Keyboard Device','1532:00C1')]},[])
        self.assertEqual(len(p['gaming_devices']),2)
        self.assertEqual(len({d['group'] for d in p['gaming_devices']}),2)
    def test_unconfirmed_oem_id(self):
        p=normalize({'devices':[row('Keyboard','Dispositivo de teclado HID','28E9:31C5')]},[])
        self.assertNotIn('NOCLIP',json.dumps(p['gaming_devices']))
    def test_fallback_group(self):
        p=normalize({'devices':[row('Mouse','Razer Viper V3 Pro','1532:00C1'),row('Keyboard','HID Keyboard Device','1532:00C1')]},[])
        self.assertEqual(len(p['gaming_devices']),1)
        self.assertIn('agrupamento por modelo','\n'.join(report_lines({'peripherals':p},{})))
    def test_no_sensitive_group_id(self):
        p=normalize({'devices':[dict(row('Mouse','Razer Viper V3 Pro','1532:00C1','private-guid'),Id='USB-PRIVATE-SERIAL')]},[])
        self.assertNotIn('private-guid',json.dumps(p)); self.assertNotIn('USB-PRIVATE-SERIAL',json.dumps(p))
    def test_vram_and_ram_display(self):
        stick={'Capacity':16*GIB,'Manufacturer':'JUHOR','PartNumber':'JHE6800','SMBIOSMemoryType':34,'ConfiguredClockSpeed':6800}
        r={'nickname':'test','hardware':{'dxgi':[{'name':'NVIDIA GeForce RTX 4070 Ti','dedicated_vram_bytes':int(11.7*GIB)}],'ram':[stick,stick],'ram_total_bytes':32*GIB}}
        s=summary(r); self.assertIn('12 GB (11.7 GB dedicada reportada)',s); self.assertIn('2 × 16.0 GB DDR5',s)
    def test_edid_without_mapping(self):
        p=normalize({'monitors':[{'Manufacturer':'AUS','Model':'XG27ACDMS'}]},[{'display':'Tela 1','width':2560,'height':1440,'hz':280,'primary':True,'targets':[]}])
        self.assertIn('2560x1440 @ 280 Hz','\n'.join(report_lines({'peripherals':p},{})))
