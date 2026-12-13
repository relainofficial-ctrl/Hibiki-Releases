import json
import random

from bot.activity.model import local
from .store import own, version


def draw(rng, weights, pools):
    ticket = rng.randrange(10000)
    for rarity, weight in enumerate(weights):
        if ticket < weight:
            return rarity, rng.choice(pools[rarity])
        ticket -= weight
    raise ValueError("Invalid rarity weights")


def resolve(c, guild, row):
    key, member, event, ts, kind, amount, rev, seed = row
    _, cfg, pools = version(c, guild, rev)
    day = local(ts).date().isoformat()
    trials, chance = amount, cfg["message"]
    if kind == "valid_voice":
        old = c.execute("SELECT seconds FROM drop_seconds WHERE guild=? AND member=?", (guild,member)).fetchone()
        trials, remainder = divmod(amount+(old[0] if old else 0), 600)
        chance = cfg["voice"]
        c.execute("INSERT OR REPLACE INTO drop_seconds VALUES(?,?,?)", (guild,member,remainder))
    count = c.execute("SELECT count(*) FROM drop_history WHERE guild=? AND member=? AND day=?",
                      (guild,member,day)).fetchone()[0]
    rng = random.Random(seed)
    hits = []
    attempts = 0
    if chance and count < cfg["cap"]:
        for trial in range(trials):
            attempts += 1
            if rng.randrange(10000) >= chance:
                continue
            rarity, code = draw(rng, cfg["weights"], pools)
            own(c,guild,member,code,ts,"drop")
            c.execute("INSERT INTO drop_history VALUES(?,?,?,?,?,?,?,?)",
                      (guild,member,day,event,trial,code,rarity,ts))
            hits.append([trial,code])
            if count+len(hits) >= cfg["cap"]:
                break
    c.execute("UPDATE drop_events SET processed=1,attempts=?,results=?,error=NULL WHERE id=?",
              (attempts,json.dumps(hits),key))


async def process(store):
    def batch(c):
        rows = c.execute("""SELECT id,member,event,stamp,kind,amount,revision,seed FROM drop_events d
            WHERE guild=? AND processed=0 AND NOT EXISTS (
                SELECT 1 FROM drop_events p WHERE p.guild=d.guild AND p.member=d.member
                AND p.processed=0 AND p.error IS NOT NULL AND p.id<d.id)
            ORDER BY error IS NOT NULL,id LIMIT 100""",(store.g,)).fetchall()
        blocked = set()
        done = 0
        for row in rows:
            if row[1] in blocked:
                continue
            c.execute("SAVEPOINT roll")
            try:
                resolve(c,store.g,row)
                done += 1
            except Exception as exc:
                c.execute("ROLLBACK TO roll")
                blocked.add(row[1])
                c.execute("UPDATE drop_events SET error=? WHERE id=?", (type(exc).__name__,row[0]))
            finally:
                c.execute("RELEASE roll")
        return done
    return await store.tx(batch)
