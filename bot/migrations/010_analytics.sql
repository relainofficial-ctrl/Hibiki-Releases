CREATE TABLE analytics_config (
 guild TEXT PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 1, minimum INTEGER NOT NULL DEFAULT 5 CHECK(minimum>=5),
 started INTEGER NOT NULL, updated INTEGER NOT NULL
);
CREATE TABLE member_samples (
 guild TEXT NOT NULL, stamp INTEGER NOT NULL, humans INTEGER NOT NULL, PRIMARY KEY(guild,stamp)
);
CREATE TABLE membership_events (
 guild TEXT NOT NULL, member TEXT NOT NULL, stamp INTEGER NOT NULL, joined INTEGER NOT NULL,
 PRIMARY KEY(guild,member,stamp,joined)
);
CREATE INDEX membership_time ON membership_events(guild,stamp);
CREATE TABLE analytics_days (
 guild TEXT NOT NULL, day INTEGER NOT NULL, sampled INTEGER NOT NULL, humans INTEGER NOT NULL,
 joins INTEGER NOT NULL, exits INTEGER NOT NULL, active INTEGER NOT NULL, messages INTEGER NOT NULL,
 seconds INTEGER NOT NULL, peak INTEGER NOT NULL, PRIMARY KEY(guild,day)
);
CREATE TABLE analytics_presence (
 guild TEXT NOT NULL, day INTEGER NOT NULL, member TEXT NOT NULL, first_join INTEGER,
 PRIMARY KEY(guild,day,member)
);
CREATE TABLE report_config (
 guild TEXT NOT NULL, kind TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 0,
 channel TEXT, minute INTEGER NOT NULL DEFAULT 540, revision INTEGER NOT NULL DEFAULT 1,
 effective INTEGER NOT NULL, PRIMARY KEY(guild,kind)
);
CREATE TABLE report_history (
 guild TEXT NOT NULL, kind TEXT NOT NULL, period INTEGER NOT NULL, due INTEGER NOT NULL,
 destination TEXT NOT NULL, state TEXT NOT NULL, attempts INTEGER DEFAULT 0,
 message TEXT, retry INTEGER NOT NULL DEFAULT 0, error TEXT, PRIMARY KEY(guild,kind,period)
);
CREATE INDEX report_wait ON report_history(guild,state,retry);
CREATE TABLE diagnostic_history (
 guild TEXT NOT NULL, stamp INTEGER NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL
);
CREATE INDEX diagnostic_time ON diagnostic_history(guild,stamp);
CREATE TABLE moderation_context (
 guild TEXT NOT NULL, event TEXT NOT NULL, channel TEXT NOT NULL, edited INTEGER NOT NULL,
 PRIMARY KEY(guild,event), FOREIGN KEY(guild,event) REFERENCES mod_events(guild,event) ON DELETE CASCADE
);
CREATE TABLE analytics_changes (
 guild TEXT NOT NULL, stamp INTEGER NOT NULL, admin TEXT NOT NULL, kind TEXT NOT NULL,
 before_value TEXT NOT NULL, after_value TEXT NOT NULL
);
CREATE INDEX analytics_orders ON shop_orders(guild,stamp);
CREATE INDEX analytics_salvage ON salvage_history(guild,stamp);
CREATE INDEX analytics_drops ON drop_history(guild,stamp);
CREATE INDEX analytics_xp ON xp_ledger(guild,processed);
CREATE INDEX analytics_spend ON coin_transactions(guild,stamp);
CREATE INDEX analytics_missions ON mission_periods(guild,start);
CREATE INDEX analytics_activity ON activity_hours(guild,hour_utc,member);
CREATE INDEX analytics_daily ON daily_receipts(guild,stamp);
CREATE TABLE analytics_items (
 guild TEXT NOT NULL, member TEXT NOT NULL, stamp INTEGER NOT NULL, rarity INTEGER NOT NULL, amount INTEGER NOT NULL
);
CREATE TRIGGER analytics_inventory_insert AFTER INSERT ON inventory BEGIN
 INSERT INTO analytics_items SELECT NEW.guild,NEW.member,NEW.updated,rarity,NEW.qty
 FROM item_master WHERE guild=NEW.guild AND code=NEW.code;
END;
CREATE TRIGGER analytics_inventory_update AFTER UPDATE OF qty ON inventory WHEN NEW.qty>OLD.qty BEGIN
 INSERT INTO analytics_items SELECT NEW.guild,NEW.member,NEW.updated,rarity,NEW.qty-OLD.qty
 FROM item_master WHERE guild=NEW.guild AND code=NEW.code;
END;
CREATE INDEX analytics_item_time ON analytics_items(guild,stamp);
