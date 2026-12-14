"""Offline Manager contract. No network listener or command execution."""
import hashlib
import json
import re
import time
from dataclasses import replace
from .content import BASE, DATA, decode, encode
from .missions.model import bounds
from .missions.store import validate as mission_check, config as mission_config
from .seasons.model import validate as season_check
from .shop.model import initial, validate_config
from .shop.store import catalogue, persist, snapshot, version


def check(ok, key):
    if not ok:
        raise ValueError(key)


def integer(v, low=0, high=100000):
    return type(v) is int and low <= v <= high


def word(s, limit=40):
    return isinstance(s,str) and 0 < len(s.strip()) <= limit and s.isprintable() and "@" not in s


def index(rows):
    result = {x["code"]:x for x in rows}
    check(len(rows)==len(result) and all(re.fullmatch("[a-z0-9_-]{1,32}", k) for k in result),"duplicate or invalid ID")
    return result


def validate(d, base=BASE):
    check(set(d)==set(base) and integer(d["schema"],1,1) and integer(d["revision"],1,10**9),"schema")
    for k in ("items","achievements","titles","templates"):
        rows = index(d[k])
        check(index(base[k]).keys() <= rows.keys(),k)
        sample = base[k][0]
        for x in rows.values():
            check(x.keys()==sample.keys() and all(type(x[f]) is type(sample[f]) for f in sample), k)
    for k in ("slots","metrics"):
        check(d[k]==base[k],k)
    ui=d["ui"]
    check(ui.keys()==base["ui"].keys(),"ui")
    for k in ("actions","layouts","controls"):
        check(list(ui[k])==list(base["ui"][k]) and all(word(v,32) for v in ui[k].values()),k)
    for label,value in ui["controls"].items():
        if any(term in label for term in ("適用","削除","購入","分解","権限","更新","確認","転生","実行","停止","取消","退会","付与","変更","解除")):
            check(value==base["ui"]["controls"][label],"protected label")
    for k in ui.keys()-{"layouts","actions","controls"}:
        check(re.fullmatch("#[0-9a-fA-F]{6}",ui[k]),k)
    keys=[key for group in d["groups"].values() for key in group]
    check(sorted(keys)==sorted(base["ranking"])==sorted(d["ranking"]) and
          all(word(v,28) for v in [*d["groups"],*d["ranking"].values()]),"ranking")
    check(1<=len(d["groups"])<=25 and all(1<=len(v)<=25 for v in d["groups"].values()),"ranking limits")
    check(all(len(set(ui[k].values()))==len(ui[k]) for k in ("actions","layouts")),"duplicate names")
    growth=d["growth"]
    check(growth.keys()==base["growth"].keys() and integer(growth["current"],1)
          and str(growth["current"]) in growth["curves"],"curve")
    for k,v in base["growth"]["curves"].items():
        check(growth["curves"].get(k)==v,"published curve")
    for k,(target,start) in growth["curves"].items():
        check(re.fullmatch("[1-9][0-9]{0,4}",k) and integer(start,1) and integer(target,99*start+9801,10**8),"curve slope")
    for k in ("xp","coins"):
        check(len(growth[k])==2 and all(integer(n) for n in growth[k]),k)
    items_by_id=index(d["items"])
    for code,v in d["events"].items():
        check(code in items_by_id and items_by_id[code]["shop"]=="limited","event product")
        if isinstance(v,dict):
            check(set(v)=={"start","end"} and all(integer(n,1,4102444800) for n in v.values())
                  and v["start"]<v["end"],"販売期間が不正です。")
        else:
            check(v in ("month","year") and base["events"].get(code)==v,"event")
    for code,v in base["events"].items():
        if isinstance(v,str):check(d["events"].get(code)==v,"既存の自動期間は変更できません。")
    check(all(x["category"]!="role" for x in d["items"]),"role")
    check(all(type(n) is int for pair in d["missions"].values() for n in pair),"missions")
    items=list(initial(1767225600,d))
    for x in items:
        check(not x.code.startswith("s20") and "@" not in x.name and "@" not in x.description,"item")
        x.validate()
    cfg=d["drops"]
    check(set(cfg)==set(base["drops"]) and type(cfg["enabled"]) is bool,"drops")
    validate_config(cfg)
    check(sum(x.shop=="daily" and x.selling and not x.retired for x in items)>=6,"daily pool")
    check(all(not w or any(x.rarity==r and x.droppable and not x.retired for x in items)
              for r,w in enumerate(cfg["weights"])),"drop pool")
    check(d["season"].keys()==base["season"].keys() and type(d["season"]["enabled"]) is bool,"season")
    season_check(d["season"])
    season=d["season"]
    check(all(integer(n,1,10**8) for n in [season["days"],season["minimum"],*season["prices"],*season["goals"]]),"season values")
    check(not season["name"] or word(season["name"],24),"name")
    check(len(d["months"])==len(d["palette"])==12 and all(word(n,16) for n in d["months"])
          and all(re.fullmatch("#[a-fA-F0-9]{6}",v) for v in d["palette"]),"months")
    check(sum(t["metric"] not in ("days","claims") for t in d["templates"])>=8,"template pool")
    goals=index(d["achievements"])
    titles=index(d["titles"])
    for a in goals.values():
        r=a["reward"]
        check(a["metric"] in d["metrics"] and integer(a["goal"],1,10**9) and set(r)=={"title","item","coins","xp"}
              and r["title"] in titles and integer(r["coins"],0,50) and integer(r["xp"],0,100)
              and (r["item"]=="" or any(x.code==r["item"] and not x.limited and not x.retired for x in items)),"achievement reward")
    for t in titles.values():
        check(t["source"]=="achievement" and t["requirement"] in goals and integer(t["rarity"],0,5)
              and word(t["ja"]) and word(t["en"]) and word(t["description"],180)
              and re.fullmatch("#[0-9a-fA-F]{6}",t["color"]),"title")
    templates=[]
    for t in d["templates"]:
        check(t["metric"] in {"choice","points","voice","mixed","claims","days"}
              and word(t["title"]) and integer(t["base"],1,100),"template")
        templates.append((t["code"],t["title"],t["metric"],t["base"]))
    check(set(d["missions"])=={"day","check","week","month"},"missions")
    for k,(xp,coins) in d["missions"].items():
        check(integer(xp) and integer(coins),k)
        mission_check(k,dict(xp=xp,coins=coins,difficulty=2,enabled=True,templates={}),templates)
    check(decode(encode(d))==d,"round trip")


def activate(c,g,d=DATA):
    """Caller holds BEGIN IMMEDIATE. Fail closed on conflicting edits."""
    check(c.in_transaction,"transaction")
    current=c.execute("SELECT revision,digest,payload FROM content_history WHERE guild=? ORDER BY revision DESC LIMIT 1",(g,)).fetchone()
    payload=encode(d)
    digest=hashlib.sha256(payload).hexdigest()
    if current and current[1]==digest:
        check(current[0]==d["revision"],"history revision")
        check(encode(json.loads(current[2]))==payload,"history mismatch")
        return
    old=json.loads(current[2]) if current else BASE
    validate(d,old)
    if current:
        check(hashlib.sha256(encode(old)).hexdigest()==current[1],"history digest")
        check(d["revision"]==current[0]+1,"stale revision")
    else:
        existing=c.execute("SELECT 1 FROM shop_versions WHERE guild=?",(g,)).fetchone()
        check(not existing or d==BASE,"activate baseline before updates")
    now=int(time.time())
    for table,key,default in (("xp_config","xp",[15,5]),("coin_config","coins",[3,1])):
        rates=d["growth"][key]
        if rates!=(old["growth"][key] if current else default):
            c.execute(f"INSERT OR IGNORE INTO {table}(guild) VALUES(?)",(g,))
            check(c.execute(f"""UPDATE {table} SET message_rate=?,voice_rate=?,revision=revision+1
                WHERE guild=? AND message_rate=? AND voice_rate=?""",(*rates,g,*old["growth"][key])).rowcount,"rate conflict")
    for t in d["templates"]:
        c.execute("""INSERT INTO mission_templates VALUES(:code,:title,:metric,:base)
            ON CONFLICT(code) DO UPDATE SET title=excluded.title,metric=excluded.metric,base=excluded.base
            WHERE title!=excluded.title OR metric!=excluded.metric OR base!=excluded.base""",t)
    if current:
        sync(c,g,old,d,now)
    c.execute("INSERT INTO content_history(guild,revision,digest,payload) VALUES(?,?,?,?)",
              (g,d["revision"],digest,json.dumps(d,ensure_ascii=False)))


def sync(c,g,old,d,now):
    items=catalogue(c,g)
    prev=index(old["items"])
    for a in d["achievements"]:
        code=a["reward"]["item"]
        if code and code in items:
            check(not items[code].retired and not items[code].limited and not items[code].role,"local reward item")

    changed=d["drops"]!=old["drops"]
    proposed=index(d["items"])
    for x in initial(now,d):
        row=proposed[x.code]
        before=prev.get(x.code)
        window=d["events"].get(x.code)!=old["events"].get(x.code)
        if before==row and not window:
            continue
        item=items.get(x.code)
        if before:
            check(item and not item.role and row["category"]==before["category"],"item type")
            diff={k:v for k,v in row.items() if v!=before[k]}
            check(all(getattr(item,k)==before[k] for k in diff),"product conflict")
            if window:
                prior=old["events"].get(x.code,{})
                check((item.starts,item.ends)==(prior.get("start",0),prior.get("end",0)),"sale conflict")
                diff.update(starts=x.starts,ends=x.ends,season=x.season)
            x=replace(item,**diff,revision=item.revision+1)
        else:
            check(not item,"product ID")
        persist(c,g,x)
        changed=True
    if changed:
        rev,cfg,_=version(c,g)
        if d["drops"]!=old["drops"]:
            check(cfg==old["drops"],"drop conflict")
            cfg=d["drops"]
        snapshot(c,g,cfg,rev+1,"manager")
    for k,(xp,coins) in d["missions"].items():
        if old["missions"][k]!=[xp,coins]:
            end=bounds(k,now)[1]
            cfg=mission_config(c,g,k,end)
            if c.execute("SELECT 1 FROM mission_settings WHERE guild=? AND kind=?",(g,k)).fetchone():
                check([cfg["xp"],cfg["coins"]]==old["missions"][k],"local mission override")
            else:
                original=dict(cfg,xp=old["missions"][k][0],coins=old["missions"][k][1])
                c.execute("INSERT INTO mission_settings(guild,kind,effective,settings,admin,changed_at) VALUES(?,?,?,?,?,?)",
                          (g,k,0,json.dumps(original),"manager",now))
            check(not c.execute("SELECT 1 FROM mission_settings WHERE guild=? AND kind=? AND effective>=?",(g,k,end)).fetchone(),"mission conflict")
            cfg.update(xp=xp,coins=coins)
            c.execute("INSERT INTO mission_settings(guild,kind,effective,settings,admin,changed_at) VALUES(?,?,?,?,?,?)",
                      (g,k,end,json.dumps(cfg),"manager",now))
    if old["season"]!=d["season"]:
        rev,effective,cfg=c.execute("SELECT revision,effective,settings FROM season_versions WHERE guild=? ORDER BY revision DESC LIMIT 1",(g,)).fetchone()
        check(effective<=now and json.loads(cfg)==old["season"],"season conflict")
        c.execute("INSERT INTO season_versions VALUES(?,?,?,?,?,?)",(g,rev+1,bounds("month",now)[1],json.dumps(d["season"]),"manager",now))
    for key,table,fields in (("titles","title_master",("en","ja","description","rarity","color","source","requirement")),
                             ("achievements","achievement_master",("metric","goal","reward"))):
        before=index(old[key])
        for row in d[key]:
            code=row["code"]
            if before.get(code)==row:
                continue
            saved=c.execute(f"SELECT {','.join(fields)} FROM {table} WHERE guild=? AND code=?",(g,code)).fetchone()
            def values(x):
                return tuple(json.dumps(x[k]) if k=="reward" else x[k] for k in fields)
            if code in before:
                check(saved==values(before[code]),"definition conflict")
                c.execute(f"UPDATE {table} SET "+",".join(k+"=?" for k in fields)+" WHERE guild=? AND code=?",(*values(row),g,code))
            else:
                check(not saved,"ID collision")
                c.execute(f"INSERT INTO {table} VALUES("+",".join("?" for _ in range(len(fields)+2))+")",(g,code,*values(row)))


def recovery(c,g,revision):
    row=c.execute("SELECT payload FROM content_history WHERE guild=? AND revision=?",(g,revision)).fetchone()
    check(row,"unknown revision")
    d=json.loads(row[0])
    latest=json.loads(c.execute("SELECT payload FROM content_history WHERE guild=? ORDER BY revision DESC LIMIT 1",(g,)).fetchone()[0])
    d["revision"]=latest["revision"]+1
    d["growth"]["curves"].update(latest["growth"]["curves"])
    validate(d,latest)
    return d
