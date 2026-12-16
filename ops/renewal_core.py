"""UPDATE20 91778d3: same DB013 validation and transaction, no CLI. Called only by the signed maintenance channel."""
import hashlib, json, os, secrets, shutil, sqlite3, time
from pathlib import Path
from contextlib import closing
from ops.reset_lab import KEEP, REBUILD, CLEAR, TABLES, check, backup
from bot.db import Database,MIGRATIONS

MARK="renewal_activity_events"
GUARD="CREATE TRIGGER frozen_snapshot_delete BEFORE DELETE ON season_snapshot BEGIN SELECT RAISE(ABORT,'final ranking'); END"
def sha(path):
    with path.open("rb") as f:return hashlib.file_digest(f,"sha256").hexdigest()

def state(c):
    tables={k for k, in c.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
    check(tables==TABLES and len(TABLES)==93,"table drift")
    check(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)] and not c.execute("PRAGMA foreign_key_check").fetchone(),"integrity")
    migrations={i:hashlib.sha256(p.read_text(encoding='utf8').encode()).hexdigest() for i,p in enumerate(sorted(MIGRATIONS.glob("*.sql")),1)}
    check(dict(c.execute("SELECT version,digest FROM schema_migrations"))==migrations,"DB013 required")
    result={}
    for k in sorted(TABLES):
        digest=hashlib.sha256()
        n=0
        for n,row in enumerate(c.execute(f'SELECT * FROM "{k}" ORDER BY rowid'),1):
            digest.update(repr(row).encode()+b'\n')
        result[k]=[n,digest.hexdigest()]
    return result

def review(c,g,*,backup_only=False):
    check(c.execute("SELECT guild_id FROM guild_settings").fetchall()==[(g,)],"guild mismatch")
    if not backup_only:
        check(not c.execute("SELECT 1 FROM sqlite_schema WHERE name=?",(MARK,)).fetchone(),"already executed")
    check(c.execute("SELECT sql FROM sqlite_schema WHERE name='frozen_snapshot_delete'").fetchone()==(GUARD,),"unexpected trigger")
    for table in TABLES:
        if any(row[1]=="guild" for row in c.execute(f'PRAGMA table_info("{table}")')):
            check(not c.execute(f'SELECT 1 FROM "{table}" WHERE guild IS NOT ? LIMIT 1',(g,)).fetchone(),"foreign guild")
    return c.execute("""SELECT DISTINCT e.member,i.role FROM equipment e JOIN item_master i USING(guild,code)
        JOIN inventory o USING(guild,member,code) WHERE e.guild=? AND o.qty>0 AND e.category='role'
        AND i.category='role' AND i.role IS NOT NULL AND NOT EXISTS
        (SELECT 1 FROM hibiki_roles h WHERE h.guild=e.guild AND h.role=i.role)""",(g,)).fetchall()

def archive(source,dest):
    check(not dest.exists(),"backup exists")
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as s,closing(sqlite3.connect(dest)) as d:
        deadline=time.monotonic()+300
        def watchdog(*_):
            check(time.monotonic()<deadline,"backup deadline")
        s.backup(d,pages=256,progress=watchdog)
        check(state(s)==state(d),"copy mismatch")
        return state(d)

def plan(source,g,folder,*,backup_only=False):
    check(source.is_file() and not source.is_symlink() and not (source.parent/'publication/pending.json').exists(),"source/pending")
    folder.mkdir(mode=0o700)
    saved=folder/'before.db'
    before=archive(source,saved)
    restored=folder/'restore.db'
    check(archive(saved,restored)==before,"restore mismatch")
    roles=Database(restored)._transaction(lambda c:review(c,g,backup_only=backup_only))
    (folder/'role-review.json').write_text(json.dumps(roles),encoding='utf8')
    assets=source.parent/'publication/assets'
    (folder/'assets').mkdir()
    for p in assets.glob('*.png'):
        check(p.is_file() and not p.is_symlink(),"unsafe asset")
        dest=folder/'assets'/p.name
        shutil.copyfile(p,dest)
        check(sha(dest)==sha(p),"asset mismatch")
    body=dict(guild=g,path=str(source),before=before,backup=sha(saved),nonce=secrets.token_hex(16),
              expires=int(time.time())+1800,roles=sha(folder/'role-review.json'),
              images={p.name:sha(p) for p in (folder/'assets').glob('*.png')})
    location=folder/'plan.json'
    location.write_text(json.dumps(body,sort_keys=True),encoding='utf8')
    return sha(location)

def consume(source,g,folder,approval,fail=False):
    file=folder/'plan.json'
    check(secrets.compare_digest(approval,sha(file)),"approval")
    p=json.loads(file.read_bytes())
    check(p['guild']==g and p['path']==str(source) and source.is_file() and not source.is_symlink()
          and time.time()<=p["expires"] and not (source.parent/'publication/pending.json').exists(),"stale")
    check(p["backup"]==sha(folder/'before.db') and p["roles"]==sha(folder/'role-review.json'),"tamper")
    for directory in [source.parent/'publication/assets',folder/'assets']:
        check({x.name:sha(x) for x in directory.glob('*.png')}==p["images"],"image drift")
    with closing(sqlite3.connect((folder/'restore.db').as_uri()+"?mode=ro",uri=True)) as db:
        check(state(db)==p["before"],"restore drift")
    def run(c):
        review(c,g)
        check(state(c)==p["before"],"stale content")
        with (folder/'consumed').open("x") as f:
            f.write(approval);f.flush();os.fsync(f.fileno())
        cutoff=int(time.time())+1
        c.execute("DROP TRIGGER frozen_snapshot_delete")
        for k in CLEAR+["analytics_days","analytics_presence"]:
            c.execute(f'DELETE FROM "{k}"')
        c.execute(GUARD)
        c.execute("UPDATE permanent_panels SET digest='',checked=0")
        c.execute("UPDATE season_final SET participants=0")
        c.execute("INSERT OR REPLACE INTO activity_cutoff VALUES(?,?)",(g,cutoff))
        for table in ("activity_detail","activity_events","mission_inputs","xp_ledger","coin_queue","drop_events"):
            c.execute(f"""CREATE TRIGGER renewal_{table} BEFORE INSERT ON {table}
                WHEN NEW.stamp < {cutoff} BEGIN SELECT RAISE(IGNORE); END""")
        if fail:raise RuntimeError("simulated")
        after=state(c)
        check(all(after[k]==p["before"][k] for k in KEEP) and all(after[k][0]==0 for k in CLEAR+['analytics_days','analytics_presence']),"scope")
        for k in ("permanent_panels","season_final"):
            check(after[k][0]==p["before"][k][0],"row loss")
        c.execute("INSERT INTO diagnostic_history VALUES(?,?,?,?)",(g,cutoff,"renewal20",approval))
        return cutoff
    return Database(source)._transaction(run)

