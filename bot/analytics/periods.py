from dataclasses import dataclass
from datetime import datetime,timedelta
from bot.activity.model import JST,local,period_start
from bot.shop.model import require

DAY = 86400
PERIODS = {"today":"今日","7":"過去7日","30":"過去30日","90":"過去90日","season":"今シーズン",
           "past":"過去シーズン","all":"累計","custom":"任意期間"}
CATEGORIES = {"overview":"概要","community":"コミュニティ","messages":"メッセージ","vc":"VC",
              "growth":"育成","economy":"経済","missions":"ミッション","collection":"コレクション","moderation":"モデレーション"}


@dataclass(frozen=True)
class Window:
    start:int
    end:int
    total:bool=False

    @property
    def days(self):
        return (self.end-self.start)//DAY

    @property
    def previous(self):
        return Window(self.start-(self.end-self.start),self.start)

    @property
    def label(self):
        if self.total:
            return "累計（記録開始以降）"
        return f"{local(self.start):%Y/%m/%d} 〜 {local(self.end-1):%Y/%m/%d}"


def window(key,now,values=None):
    today = period_start("today",now)
    end = today+DAY
    if key=="custom":
        a,b = [int(datetime.strptime(x,"%Y-%m-%d").replace(tzinfo=JST).timestamp()) for x in values]
        require(0<=a<=b<=today and b-a<366*DAY,"過去から今日までの366日以内を指定してください。")
        return Window(a,b+DAY)
    if key=="past":
        if values:
            return Window(*values)
        end = period_start("month",now)
        return Window(period_start("month",end-1),end)
    if key=="all":
        return Window(0,end,True)
    return Window(period_start(key,now),end)


def bucket(ts,unit):
    if unit=="week":
        return local(period_start("week",ts)).strftime("%Y-%m-%d")
    return local(ts).strftime("%Y-%m" if unit=="month" else "%Y-%m-%d")


def comparison(value,before):
    if value is None or before is None or before<=0:
        return ""
    return f"{(value-before)/before:+.1%}"
