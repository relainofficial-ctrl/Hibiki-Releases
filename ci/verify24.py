"""Run from the repo root with paths to previously unpacked Beta.15 and Beta.17. Synthetic data only."""
import os,sys,tempfile,subprocess
from pathlib import Path
script="""
import sqlite3,asyncio,sys,json,hashlib
from pathlib import Path
from bot import VERSION
from bot.db import Database,MIGRATIONS
from ops.renewal_core import state
from bot.publisher import Publisher
from bot.manager import activate
from bot.profile.store import Profiles
from bot.shop.store import own
from bot.exchange import install,images
from bot.maintenance import Control
from bot.shop import model
folder=Path(sys.argv[1])
db=Database(folder/'bot.sqlite3')
db._initialize(12,MIGRATIONS)
pub=Publisher(db,12,folder/'unused')
if VERSION.endswith(".15"):
    sys.path.insert(0,sys.argv[2])
    from workspace import Workspace
    from atelier import add
    db._transaction(activate,"12")
    asyncio.run(Profiles(db,12).initialize())
    ws=Workspace(folder/'ws')
    add(ws,'2027-01')
    install(ws.data,images(ws.data,ws.assets),pub.assets)
    with ws.local():db._transaction(activate,"12",ws.data)
    from copy import deepcopy
    ws.start(deepcopy(ws.data))
    ws.data['items'][0]['price']+=1
    with ws.local():db._transaction(activate,"12",ws.data)
    def seed(c):
        c.execute("INSERT OR REPLACE INTO activity_cutoff VALUES('12',100)")
        for t in ("activity_detail","activity_events","mission_inputs","xp_ledger","coin_queue","drop_events"):
            c.execute(f"CREATE TRIGGER renewal_{t} BEFORE INSERT ON {t} WHEN NEW.stamp < 100 BEGIN SELECT RAISE(IGNORE); END")
        c.execute("INSERT INTO users(guild_id,user_id,stats_public) VALUES('12','44',0)")
        c.execute("INSERT INTO hibiki_roles VALUES('12','admin','55','[]',1)")
        c.execute("INSERT INTO permanent_panels VALUES('p','12','1','42','all','[\\"shop\\"]','{\\"title\\":\\"test\\"}',0,0,'xp_month',15,1,'稼働中','old',1,1,1)")
        c.execute("INSERT INTO xp_players VALUES('12','44','99','3',1,0,2,1)")
        c.execute("INSERT INTO wallets VALUES('12','44','456','456','0',55)")
        own(c,'12','44','voyage_outfit_01',1781000001,'regular')
    db._transaction(seed)
else:
    assert VERSION.endswith(".17")
pub.boot()
ctl=Control(db,12,folder/'unused')
assert ctl.info()['used'] and ctl.info()['revision']==3
assert len(pub.handle({"op":"read","revision":3})["definition"]["items"])==89
def inspect(c):
    assert c.execute("select count(*) from sqlite_schema where type='trigger' and name like 'renewal_%'").fetchone()[0]==6
    return state(c)
fp=db._transaction(inspect)
file=folder/'baseline.json'
if file.exists():assert json.loads(file.read_text())==json.loads(json.dumps(fp))
else:file.write_text(json.dumps(fp))
print(VERSION,len(fp),'tables / 89 definitions / 6 cutoff triggers / r3 OK')
"""
with tempfile.TemporaryDirectory() as td:
    for root in sys.argv[1:]:
        env=dict(os.environ,PYTHONPATH=str(Path(root).resolve()),PYTHONUTF8="1")
        subprocess.run([sys.executable,"-B","-c",script,td,str(Path('desktop').resolve())],cwd=root,env=env,check=True)
    assert len(sys.argv)==3
    print("All table fingerprints match")
