import unittest
from unittest.mock import patch
from PIL import ImageDraw
from bot.profile import cards,preview
from bot.shop.model import initial
from bot.studio import products,progress,podium
from bot.shop.views import buying_state
from types import SimpleNamespace as NS


class Layout(unittest.TestCase):
    def test_purchase_states(self):
        item=next(initial(1800000000))
        player=NS(level=1,prestige=0)
        self.assertEqual(buying_state(item,player,0,True),"残高不足")
        self.assertEqual(buying_state(item,player,item.cost,True),"購入可能")
        self.assertEqual(buying_state(item,player,item.cost,True,False),"条件未達成")
        self.assertEqual(buying_state(item,player,item.cost,False),"販売停止")

    def test_text_bounds(self):
        original=ImageDraw.ImageDraw.text
        case=self
        seen=[]
        def draw(d,xy,text,*args,**kw):
            font=kw.get("font")
            if font and text:
                x,y,r,b=d.textbbox(xy,text,font=font,anchor=kw.get("anchor"))
                w,h=d._image.size
                case.assertTrue(0<=x<r<=w and 0<=y<b<=h,(text,x,y,r,b,w,h))
                for target,rect,label in seen:
                    if d is target:
                        a,c,e,f=rect
                        case.assertFalse(max(x,a)<min(r,e) and max(y,c)<min(b,f),(label,text))
                seen.append((d,(x,y,r,b),text))
            return original(d,xy,text,*args,**kw)
        with patch.object(ImageDraw.ImageDraw,"text",draw):
            name="長い名前Hibiki"*14
            cards.render(dict(preview.BASE,name=name,bio=name,level=100))
            cards.render(dict(preview.BASE,name=name,detail=True,metrics=[("活動日数","128日")]*6))
            podium([(1,name,"1,234,567 XP"),(1,name,"123 XP"),(3,name,"123 XP")])
            progress([(name,2,100,"受取可能","10,000 XP ・ 5,000 C")]*9)
            items=list(initial(1800000000))[:6]
            for count in (2,3):
                products(items,"C",{},{x.code:"所持済み ×12 ・ 条件未達成" for x in items},count)
        self.assertGreater(len(seen),90)
