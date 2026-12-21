import unittest
from peripherals import normalize, primary_resolution, report_lines

class InventoryTests(unittest.TestCase):
    def test_primary_desktop(self):
        p=normalize({},[{'display':'Display 2','width':1920,'height':1080,'hz':60,'primary':False},{'display':'Display 1','width':2560,'height':1440,'hz':280,'primary':True}])
        self.assertEqual(primary_resolution(p),'2560x1440')
        self.assertTrue(any('2560x1440 @ 280 Hz' in x for x in report_lines({'peripherals':p},{})))
    def test_usb_related_and_generic(self):
        p=normalize({'devices':[{'Class':'Mouse','Name':'Mouse compatível com HID','VID':'1532','PID':'1234'},{'Class':'USB','Name':'Test mouse product','VID':'1532','PID':'1234'}]},[])
        self.assertEqual(p['devices'][0]['related_usb_name'],'Test mouse product')
        self.assertEqual(p['devices'][0]['usb_vendor_hint'],'Razer')
        self.assertTrue(any('confirme' in x for x in report_lines({'peripherals':p},{})))
    def test_missing_and_manual(self):
        p=normalize({},[])
        lines=report_lines({'peripherals':p},{'Teclado':'Titorion Noclip'})
        self.assertTrue(any('Mouse: Não identificado' in x for x in lines))
        self.assertTrue(any('confirmado manualmente' in x and 'Titorion' in x for x in lines))
