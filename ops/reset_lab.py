"""Synthetic rehearsal only. No production path, token, bot instance or Discord adapter."""
import hashlib
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from bot.db import Database
from bot.manager import activate,check
from bot.profile.store import Profiles
from bot.seasons.store import Seasons
from bot.activity.store import record
from bot.growth.store import GrowthStore
from bot.economy.store import Economy
from bot.missions.store import MissionStore
from bot.shop.store import own
from bot.shop.drops import process

KEEP = set("""schema_migrations guild_settings users hibiki_roles hibiki_role_history activity_settings
analytics_changes analytics_config coin_config coin_preferences diagnostic_history member_samples
membership_events mission_errors mission_preferences mission_settings mission_templates mod_changes
mod_config mod_events moderation_context profile_config profiles report_config report_history
season_assets season_preferences season_rewards season_versions seasons shop_products shop_rotation
shop_versions title_master xp_config xp_notifications item_master achievement_master content_history""".split())
REBUILD = set("""activity_cutoff analytics_days analytics_presence permanent_panels season_final""".split())
CLEAR = """achievement_rewards favorite_achievement favorite_collection equipped_title equipment
achievement_history achievement_progress achievement_queue activity_detail activity_events activity_hours
analytics_items coin_daily coin_legacy coin_queue coin_seasons coin_transactions daily_receipts deferred_missions
discoveries discovery_rarity drop_events drop_history drop_legacy drop_seconds inventory mission_completions
mission_days mission_inputs mission_legacy mission_rewards mission_assignments mission_periods owned_titles
role_sync salvage_history season_deliveries season_eligibility season_notifications season_queue
season_review season_snapshot shop_orders wallets xp_history xp_ledger xp_legacy xp_players xp_scores""".split()
TABLES = KEEP | REBUILD | set(CLEAR)
G="12"
T=1781000000
NOTES = {
    "activity_cutoff":"旧時刻の流入を拒否",
    "analytics_days":"旧集計を破棄し次の観測から",
    "analytics_presence":"旧日別活動を破棄",
    "permanent_panels":"投稿・設定を維持し描画ハッシュと確認時刻だけ無効化",
    "season_final":"確定日時は保持し人数だけゼロ化",
    "role_sync":"同期要求を破棄。Discord操作なし",
    "users":"公開範囲と表示設定を維持",
    "mission_preferences":"通知設定・最終通知日は維持",
    "report_history":"運用履歴。送信中は処理を拒否",
}


def tables(c):
    return {r[0] for r in c.execute("SELECT name FROM sqlite_schema WHERE type='table'")}


def fingerprint(c):
    check(tables(c)==TABLES,"unclassified table")
    check(c.execute("PRAGMA integrity_check").fetchall()==[("ok",)] and
          not c.execute("PRAGMA foreign_key_check").fetchall(),"integrity")
    return {k:(len(rows),hashlib.sha256(repr(rows).encode()).hexdigest())
            for k in sorted(TABLES) for rows in [c.execute(f'SELECT * FROM "{k}" ORDER BY rowid').fetchall()]}


def backup(source,target):
    check(not target.exists(),"occupied")
    with closing(sqlite3.connect(source.as_uri()+"?mode=ro",uri=True)) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
        check(fingerprint(src)==fingerprint(dst),"restore mismatch")
        return fingerprint(dst)


def populate(c):
    activate(c,G)
    for sql in (
        "INSERT INTO users(guild_id,user_id,stats_public) VALUES('12','44',0)",
        "INSERT INTO hibiki_roles VALUES('12','admin','55','[]',1)",
        "INSERT INTO profiles VALUES('12','44',1,'{\"public\":false}')",
        "INSERT INTO mod_events VALUES('12','event','44',1,'spam','test',1,1,'{}','none','none','test',0)",
        "INSERT INTO permanent_panels VALUES('p','12','1','42','all','[]','{}',0,0,'xp',15,1,'稼働中','old',1,1,1)",
        "INSERT INTO xp_players VALUES('12','44','99','3',1,0,1,1)",
        "INSERT INTO xp_history VALUES(1,'12','44',1,'1','3',0,'0','old')",
        "INSERT INTO role_sync VALUES('12','44','56',1,'pending',1,NULL,1)",
        "INSERT INTO deferred_missions VALUES('12','44',1,1,1,1,'paused')",
        "INSERT INTO season_snapshot SELECT guild,season,'xp','44','2000',1,1 FROM seasons",
        "INSERT INTO season_queue(guild,season,member,tier) SELECT guild,season,'44',tier FROM season_rewards LIMIT 1",
        "INSERT INTO season_notifications SELECT guild,season,'44','reward','test' FROM seasons",
        "INSERT INTO season_eligibility SELECT guild,season,'44',1,8,'2000',1 FROM seasons",
    ):
        c.execute(sql)
    own(c,G,"44","background_1",T-20,"regular")
    c.execute("INSERT INTO equipment VALUES('12','44','background','background_1')")
    record(c,G,44,10,"m:1",T-30,"",[])
    record(c,G,44,10,"vc:1",T-700,"",[],seconds=600,active=600)


def role_review(c):
    """Advisory only. Only known cosmetic bindings, never delegated roles."""
    return c.execute("""SELECT DISTINCT e.member,i.role FROM equipment e
        JOIN item_master i USING(guild,code)
        JOIN inventory o USING(guild,member,code)
        WHERE e.guild=? AND o.qty>0 AND e.category='role' AND i.category='role'
        AND i.role IS NOT NULL AND NOT EXISTS (
        SELECT 1 FROM hibiki_roles h WHERE h.guild=e.guild AND h.role=i.role)""",(G,)).fetchall()


class Lab:
    def __init__(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.root=Path(self.tmp.name).resolve()
        self.src=Database(self.root/"synthetic.db")
        self.copy=Database(self.root/"restored.db")
        self.archive=self.root/"sealed.db"

    async def build(self):
        await self.src.initialize(12)
        await Profiles(self.src,12).initialize(T)
        await Seasons(self.src,12).initialize(T)
        self.src._transaction(populate)
        m=MissionStore(self.src,12)
        await m.checkin(44,T-25)
        await m.process()
        await Economy(self.src,12).process()
        await GrowthStore(self.src,12).process()
        await Profiles(self.src,12).process(44)
        def pending(c):
            record(c,G,44,10,"m:pending",T-10,"",[])
            c.execute("INSERT OR IGNORE INTO achievement_queue VALUES('12','44',NULL)")
            c.execute("INSERT OR IGNORE INTO owned_titles VALUES('12','44','messages_100',1)")
            c.execute("INSERT INTO equipped_title VALUES('12','44','messages_100')")
            c.execute("INSERT OR IGNORE INTO achievement_history VALUES('12','44','messages_100',1,'100')")
            c.execute("INSERT OR IGNORE INTO achievement_rewards VALUES('12','44','messages_100','r','{}')")
            c.execute("INSERT INTO favorite_achievement VALUES('12','44','messages_100')")
            for table,values in {
                "activity_cutoff":(12,1), "activity_settings":(12,1,"{}"),
                "analytics_changes":(12,1,44,"week","{}","{}"),"analytics_config":(12,1,5,1,1),
                "analytics_days":(12,1,1,5,1,0,1,5,60,2),"analytics_presence":(12,1,44,1),
                "coin_preferences":(12,44,0,0),"diagnostic_history":(12,1,"old","test"),
                "hibiki_role_history":(12,"admin",1,1,1,"{}","{}"),
                "member_samples":(12,1,5),"membership_events":(12,44,1,1),
                "mission_errors":(1,12,1,"retry","test"),"mission_preferences":(12,44,0,0,0,"dm",None),
                "mission_settings":(1,12,"day",1,'{"enabled":true,"xp":300,"coins":150,"difficulty":2,"templates":{}}',1,1),
                "mod_changes":(12,1,1,1,"{}","{}"),"mod_config":(12,1,'{"test":true}'),
                "moderation_context":(12,"event",12,1),"report_config":(12,"week",0,None,540,1,1),
                "report_history":(12,"week",1,1,2,"sent",1,1,0,None),
                "season_preferences":(12,44,0,0,0,0),"shop_rotation":(12,"2026-06-09",1,"gem_01"),
                "xp_notifications":(12,44,"off","dm"),
                "coin_legacy":("old",),"drop_legacy":("old",),"xp_legacy":("old",),"mission_legacy":("old",),
                "drop_history":(12,44,"2026-06-09","old",1,"gem_01",0,1),"drop_seconds":(12,44,90),
                "salvage_history":(12,"ref",44,"{}",20,1),"season_review":(12,"2026-06",44),
                "shop_orders":(12,"buy",44,"background_1","regular",1000,1),
                "seasons":(12,"2026-05",0,"test","#112233",1777561200,1780239600,1780844400,1,1,"final",""),
                "season_final":(12,"2026-05",T-1,1)
            }.items():
                c.execute(f"INSERT INTO {table} VALUES("+",".join("?" for _ in values)+")",values)
            c.execute("INSERT INTO season_deliveries SELECT guild,season,member,tier,1 FROM season_queue")
            own(c,G,"44","gem_01",T-1,"drop")
            c.execute("INSERT INTO favorite_collection VALUES('12','44','gem_01')")
        self.src._transaction(pending)

    def preview(self):
        self.before=backup(self.src.path,self.archive)
        check(backup(self.archive,self.copy.path)==self.before,"restore")
        self.sha=hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.token=hashlib.sha256(repr(self.before).encode()+self.sha.encode()).hexdigest()
        self.review=self.copy._transaction(role_review)
        self.changes={k:0 if k in KEEP else 1 if k=="activity_cutoff" else v[0] for k,v in self.before.items()}
        return self.changes,self.token

    def apply(self,approval,fail=False):
        check(approval==self.token and self.sha==hashlib.sha256(self.archive.read_bytes()).hexdigest(),"approval")
        check(self.copy.path.resolve()==self.root/"restored.db" and not self.copy.path.samefile(self.src.path),"isolation")
        check(self.src._transaction(fingerprint)==self.before,"source drift")
        def run(c):
            check(not c.execute("SELECT 1 FROM sqlite_schema WHERE name='renewal_activity_events'").fetchone(),"already reset")
            check(c.execute("SELECT guild_id FROM guild_settings").fetchall()==[(G,)] and fingerprint(c)==self.before,"stale plan")
            check(not c.execute("SELECT 1 FROM report_history WHERE state IN ('pending','retry','sending')").fetchone(),"pending report")
            trigger=c.execute("SELECT sql FROM sqlite_schema WHERE name='frozen_snapshot_delete'").fetchone()[0]
            c.execute("DROP TRIGGER frozen_snapshot_delete")
            for k in CLEAR+["analytics_days","analytics_presence"]:
                c.execute(f'DELETE FROM "{k}"')
            c.execute(trigger)
            c.execute("UPDATE permanent_panels SET digest='',checked=0")
            c.execute("UPDATE season_final SET participants=0")
            c.execute("INSERT OR REPLACE INTO activity_cutoff VALUES(?,?)",(G,T))
            for table in ("activity_detail","activity_events"):
                c.execute(f"""CREATE TRIGGER renewal_{table} BEFORE INSERT ON {table}
                    WHEN NEW.stamp < {T} BEGIN SELECT RAISE(IGNORE); END""")
            if fail:
                raise RuntimeError("injected failure")
            state=fingerprint(c)
            check(all(state[k]==self.before[k] for k in KEEP) and all(state[k][0]==0 for k in CLEAR),"scope")
            c.execute("INSERT INTO diagnostic_history VALUES(?,?,?,?)",(G,T,"renew17",self.sha))
        self.copy._transaction(run)

    async def restart(self):
        db=Database(self.copy.path)
        await db.initialize(12)
        db._transaction(activate,G)
        def replay(c):
            record(c,G,44,10,"m:pending",T-10,"",[])
            c.execute("INSERT OR IGNORE INTO activity_events VALUES('late','12','44','valid_voice',?,600,'2026-06')",(T-700,))
        db._transaction(replay)
        s=Seasons(db,12)
        await s.initialize(T+1)
        await s.distribute(T+1)
        await MissionStore(db,12).process()
        await GrowthStore(db,12).process(retry=True)
        await Economy(db,12).process(retry=True)
        await process(s)
        await Profiles(db,12).process()
        self.after=db._transaction(fingerprint)
        check(all(self.after[k][0]==0 for k in CLEAR),"replay")
        check(self.src._transaction(fingerprint)==self.before,"source changed")
        check(hashlib.sha256(self.archive.read_bytes()).hexdigest()==self.sha,"archive changed")

    def report(self):
        out=[["table","分類","事前行数","処理予定","再起動後行数","備考"]]
        for k in sorted(TABLES):
            kind="維持" if k in KEEP else "再生成" if k in REBUILD else "初期化"
            note=NOTES.get(k,"監査1行追記" if k=="diagnostic_history" else "")
            out.append([k,kind,self.before[k][0],self.changes[k],self.after[k][0],note])
        return out
