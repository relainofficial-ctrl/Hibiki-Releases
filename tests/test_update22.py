import unittest
from unittest.mock import patch
from types import SimpleNamespace
from bot.growth import model
from bot.seasons import ranking as rank
from bot.content import BASE
from copy import deepcopy


class Update22(unittest.TestCase):
    def test_prestige_switch_preserves_surplus(self):
        settings=deepcopy(BASE["growth"])
        self.addCleanup(model.bind_growth,deepcopy(settings))
        old=model.Player(progress=64800*60+37,level=100)
        settings["curves"]["3"]=[74520,72]
        settings["current"]=3
        model.bind_growth(settings)
        self.assertEqual(model.Player().curve,3)
        self.assertEqual(model.advance(old).curve,2)
        new=model.advance(old,manual=True)
        self.assertEqual((new.prestige,new.progress,new.curve),(1,37,3))
        self.assertEqual(model.advance(model.Player(automatic=True),74520*60*3+2).progress,2)
        costs=model.CURVES[3]
        self.assertLessEqual(costs[1],model.CURVES[2][1])
        self.assertTrue(all(x<y for x,y in zip(costs,costs[1:])))
    def test_page_ends_ties_and_hidden(self):
        raw={str(i):501-i//13 for i in range(503)}
        visible={k:True for k in raw if k!="0"}
        public={k:v for k,v in raw.items() if k in visible}
        ref=list(rank.places(public).items())
        season=SimpleNamespace(key="2026-12",state="open")
        c=unittest.mock.Mock()
        c.execute.return_value.fetchone.return_value=None
        with patch.object(rank,"visibility",return_value=visible),patch.object(rank,"scores",return_value={"messages":(raw,1)}),patch.object(rank,"currency",return_value=SimpleNamespace(unit="C")):
            for p in [0,1,25,49,50,100]:
                r=rank.board(c,"1",season,"messages","15",p,0)
                start=min(50,p)*10
                self.assertEqual([(k,n) for k,v,n in r.rows],ref[start:start+10])
                self.assertEqual((r.mine,r.gap),(13,"1件"))
            r=rank.board(c,"1",season,"messages","0",0,0)
            self.assertIsNone(r.mine)
            self.assertIsNone(r.gap)
    def test_single_metric(self):
        c=unittest.mock.Mock()
        c.execute.return_value=[("1",42)]
        season=SimpleNamespace(key="2026-12",start=5,end=99)
        self.assertEqual(rank.scores(c,"1",season,0,["vc_month"]),{"vc_month":({"1":42},1)})
        self.assertNotIn("DISTINCT",c.execute.call_args.args[0])
        self.assertEqual(c.execute.call_args.args[1],("1",5,99))
