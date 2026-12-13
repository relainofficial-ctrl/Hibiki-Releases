CREATE TABLE season_versions (
 guild TEXT NOT NULL, revision INTEGER NOT NULL, effective INTEGER NOT NULL,
 settings TEXT NOT NULL, admin TEXT NOT NULL, stamp INTEGER NOT NULL, PRIMARY KEY(guild,revision)
);
CREATE TABLE seasons (
 guild TEXT NOT NULL, season TEXT NOT NULL, number INTEGER NOT NULL, name TEXT NOT NULL,
 color TEXT NOT NULL, start INTEGER NOT NULL, end INTEGER NOT NULL, deadline INTEGER NOT NULL,
 revision INTEGER NOT NULL, enabled INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('open','closing','final')),
 reason TEXT NOT NULL DEFAULT '', PRIMARY KEY(guild,season), UNIQUE(guild,number),
 FOREIGN KEY(guild,revision) REFERENCES season_versions(guild,revision)
);
CREATE TABLE season_preferences (
 guild TEXT NOT NULL, member TEXT NOT NULL, participating INTEGER NOT NULL DEFAULT 1,
 start_notice INTEGER NOT NULL DEFAULT 0, end_notice INTEGER NOT NULL DEFAULT 0, reward_notice INTEGER NOT NULL DEFAULT 0,
 PRIMARY KEY(guild,member)
);
CREATE TABLE season_review (
 guild TEXT NOT NULL, season TEXT NOT NULL, member TEXT NOT NULL,
 PRIMARY KEY(guild,season,member)
);
CREATE TRIGGER completed_season_review AFTER DELETE ON achievement_queue
BEGIN
 DELETE FROM season_review WHERE guild=OLD.guild AND member=OLD.member AND member!='';
END;
CREATE TABLE season_assets (
 guild TEXT NOT NULL, season TEXT NOT NULL, code TEXT NOT NULL, purpose TEXT NOT NULL, png BLOB NOT NULL,
 PRIMARY KEY(guild,code), FOREIGN KEY(guild,season) REFERENCES seasons(guild,season)
);
CREATE TABLE season_rewards (
 guild TEXT NOT NULL, season TEXT NOT NULL, tier TEXT NOT NULL, threshold INTEGER NOT NULL,
 item TEXT, title TEXT, label TEXT NOT NULL, PRIMARY KEY(guild,season,tier),
 FOREIGN KEY(guild,season) REFERENCES seasons(guild,season)
);
CREATE TABLE season_final (
 guild TEXT NOT NULL, season TEXT NOT NULL, stamp INTEGER NOT NULL, participants INTEGER NOT NULL,
 PRIMARY KEY(guild,season), FOREIGN KEY(guild,season) REFERENCES seasons(guild,season)
);
CREATE TABLE season_snapshot (
 guild TEXT NOT NULL, season TEXT NOT NULL, metric TEXT NOT NULL, member TEXT NOT NULL,
 score TEXT NOT NULL, denominator INTEGER NOT NULL, place INTEGER NOT NULL,
 PRIMARY KEY(guild,season,metric,member), FOREIGN KEY(guild,season) REFERENCES seasons(guild,season)
);
CREATE INDEX season_places ON season_snapshot(guild,season,metric,place);
CREATE TABLE season_eligibility (
 guild TEXT NOT NULL, season TEXT NOT NULL, member TEXT NOT NULL, public INTEGER NOT NULL,
 days INTEGER NOT NULL, units TEXT NOT NULL, prize_place INTEGER,
 PRIMARY KEY(guild,season,member), FOREIGN KEY(guild,season) REFERENCES seasons(guild,season)
);
CREATE TABLE season_queue (
 id INTEGER PRIMARY KEY, guild TEXT NOT NULL, season TEXT NOT NULL, member TEXT NOT NULL, tier TEXT NOT NULL,
 attempts INTEGER NOT NULL DEFAULT 0, error TEXT, UNIQUE(guild,season,member,tier),
 FOREIGN KEY(guild,season,tier) REFERENCES season_rewards(guild,season,tier)
);
CREATE TABLE season_deliveries (
 guild TEXT NOT NULL, season TEXT NOT NULL, member TEXT NOT NULL, tier TEXT NOT NULL, stamp INTEGER NOT NULL,
 PRIMARY KEY(guild,season,member,tier), FOREIGN KEY(guild,season,tier) REFERENCES season_rewards(guild,season,tier)
);
CREATE TABLE season_notifications (
 guild TEXT NOT NULL, season TEXT NOT NULL, member TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL,
 PRIMARY KEY(guild,season,member,kind)
);
CREATE TABLE deferred_missions (
 guild TEXT NOT NULL, member TEXT NOT NULL, period INTEGER NOT NULL, slot INTEGER NOT NULL,
 requested INTEGER NOT NULL, earned INTEGER NOT NULL, error TEXT NOT NULL,
 PRIMARY KEY(guild,member,period,slot,earned)
);
CREATE TRIGGER frozen_snapshot_update BEFORE UPDATE ON season_snapshot BEGIN SELECT RAISE(ABORT,'final ranking'); END;
CREATE TRIGGER frozen_snapshot_delete BEFORE DELETE ON season_snapshot BEGIN SELECT RAISE(ABORT,'final ranking'); END;
CREATE TRIGGER frozen_snapshot_insert BEFORE INSERT ON season_snapshot
WHEN EXISTS(SELECT 1 FROM season_final WHERE guild=NEW.guild AND season=NEW.season)
BEGIN SELECT RAISE(ABORT,'final ranking'); END;
CREATE TRIGGER final_season_locked BEFORE UPDATE ON seasons WHEN OLD.state='final'
BEGIN SELECT RAISE(ABORT,'final season'); END;
CREATE TRIGGER frozen_eligibility BEFORE UPDATE ON season_eligibility
BEGIN SELECT RAISE(ABORT,'final eligibility'); END;
