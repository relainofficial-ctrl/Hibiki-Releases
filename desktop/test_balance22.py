import unittest,tempfile
from copy import deepcopy
from unittest.mock import patch
from test_manager import Manager,app,Workspace,BASE
from manager import Bulk,guidance
from balance import forecast,PLAN,settings
from atelier import add
from bot.exchange import restart

class Balance(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.ws=Workspace(td.name)
        self.win=Manager(self.ws)
        self.addCleanup(self.win.close)
        self.win.go(5)
        self.f=self.win.forms
    def test_89_roundtrip(self):
        add(self.ws,"2027-01")
        before=deepcopy(self.ws.items)
        self.ws.start(self.ws.data)
        self.f.draw()
        self.f.try_plan()
        self.assertEqual(self.ws.data["growth"]["current"],2)
        self.f.save()
        self.assertEqual(self.ws.data["growth"]["curves"]["3"],[74520,72])
        self.assertTrue(restart(self.ws.base,self.ws.data))
        self.f.fields[4][2].setValue(74700)
        self.f.save()
        after=Workspace(self.ws.root)
        self.assertEqual(after.items,before)
        self.assertEqual(len(after.items),89)
        self.assertEqual(after.data["growth"]["current"],3)
        self.assertEqual(after.data["growth"]["curves"]["3"],[74700,72])
    def test_30_days(self):
        a=forecast(BASE,settings(BASE))
        self.assertEqual((a['xp'],a['coins']),(61500,22800))
        b=forecast(BASE,PLAN)
        self.assertEqual((b['xp'],b['coins']),(62400,22800))
        self.assertEqual(forecast(BASE,PLAN,missions=False)['days'],69)
        self.assertIsNone(forecast(BASE,(0,0,0,0,74520,72),missions=False)['days'])
    def test_bad_target(self):
        before=deepcopy(self.ws.data)
        self.f.fields[4][2].setValue(500)
        with patch.object(self.win,'warn') as report:
            self.f.save()
            report.assert_called_once()
        self.assertEqual(self.ws.data,before)
        self.assertIn("初期係数",self.f.forecast.text())
        self.assertIn("書込",guidance(PermissionError()))
    def test_price(self):
        codes=['background_1','background_2']
        old=[self.ws.get(c)['price'] for c in codes]
        dlg=Bulk(self.win,codes)
        dlg.fields.setCurrentIndex(dlg.fields.findData("percent"))
        dlg.widgets['percent'].setValue(10)
        self.assertEqual([self.ws.get(c)['price'] for c in codes],old)
        dlg.apply()
        self.assertEqual([self.ws.get(c)['price'] for c in codes],[(p*110+50)//100 for p in old])
    def test_quick(self):
        self.win.go(1)
        with patch.object(Bulk,'exec',return_value=0) as obj:self.win.pricing()
        obj.assert_called_once()
