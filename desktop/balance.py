"""Pure projections over definitions. No connection, DB or reward writer."""
from bot.growth.model import thresholds,UNIT
from math import ceil
from statistics import median

MODELS={"低活動":(10,30),"標準":(30,120),"高活動":(60,240),"投稿中心":(60,0),"VC中心":(0,180)}
PLAN=(16,5,3,1,74520,72)

def settings(doc):
    g=doc["growth"]
    return (*g["xp"],*g["coins"],*g["curves"][str(g["current"])])

def forecast(doc,params,mode="標準",missions=True):
    msg,minutes=MODELS[mode]
    mx,vx,mc,vc,target,initial=params
    if not (1<=initial<=100000 and initial*99+9801<=target<=10**8):
        raise ValueError("転生XPは初期係数 × 99 ＋ 9,801 以上、1億以下にしてください。")
    if not all(0<=n<=100000 for n in params[:4]):
        raise ValueError("活動報酬は 0〜100,000 の範囲で指定してください。")
    curve=thresholds(target,initial)
    daily=(msg*mx+minutes*vx,msg*mc+minutes*vc)
    def earned(days,i):
        return daily[i]*days + (sum(doc["missions"][k][i]*(days//n) for k,n in
            (("check",1),("day",1),("week",7),("month",30))) if missions else 0)
    def reach(xp):
        if not earned(210,0):return None
        left,right=1,210*ceil(xp/earned(210,0))
        while left<right:
            mid=(left+right)//2
            if earned(mid,0)>=xp:right=mid
            else:left=mid+1
        return left
    prices=[x["price"]*(100-x["discount"])//100 for x in doc["items"]
            if x["shop"]=="regular" and x["selling"] and not x["retired"]]
    price=median(prices) if prices else None
    coins=earned(30,1)
    return dict(xp=earned(30,0),coins=coins,level10=reach(curve[9]//UNIT),
                level50=reach(curve[49]//UNIT),days=reach(target),target=target,
                price=price,buy=coins//price if price else None,
                messages=msg*mx,voice=minutes*vx)

def display(a,b):
    def pair(k,unit=""):
        def fmt(x):return f"{x:,.0f}{unit}" if x is not None else "—"
        return fmt(a[k])+" → "+fmt(b[k])
    return ("Lv.10  "+pair("level10","日")+"     Lv.50  "+pair("level50","日")+"     転生  "+pair("days","日")+
            "\n30日間   "+pair("xp"," XP")+"   /   "+pair("coins"," C")+
            "\n常設価格の中央値   "+pair("price"," C")+"   /   購入換算   "+pair("buy","個"))
