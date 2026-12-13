CREATE TABLE profile_config (
 guild TEXT PRIMARY KEY, revision INTEGER NOT NULL, data TEXT NOT NULL, errors INTEGER DEFAULT 0, last_error TEXT
);
CREATE TABLE profiles (
 guild TEXT NOT NULL, member TEXT NOT NULL, revision INTEGER NOT NULL, data TEXT NOT NULL,
 PRIMARY KEY(guild,member)
);
CREATE TABLE achievement_master (
 guild TEXT NOT NULL, code TEXT NOT NULL, metric TEXT NOT NULL, goal INTEGER NOT NULL, reward TEXT NOT NULL,
 PRIMARY KEY(guild,code)
);
CREATE TABLE achievement_progress (
 guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, amount TEXT NOT NULL, target TEXT NOT NULL,
 PRIMARY KEY(guild,member,code)
);
CREATE TABLE achievement_history (
 guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, stamp INTEGER NOT NULL, target TEXT NOT NULL,
 PRIMARY KEY(guild,member,code)
);
CREATE TABLE achievement_rewards (
 guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, reference TEXT UNIQUE NOT NULL, reward TEXT NOT NULL,
 PRIMARY KEY(guild,member,code), FOREIGN KEY(guild,member,code) REFERENCES achievement_history(guild,member,code)
);
CREATE TABLE title_master (
 guild TEXT NOT NULL, code TEXT NOT NULL, en TEXT NOT NULL, ja TEXT NOT NULL, description TEXT NOT NULL,
 rarity INTEGER NOT NULL, color TEXT NOT NULL, source TEXT NOT NULL, requirement TEXT NOT NULL,
 PRIMARY KEY(guild,code)
);
CREATE TABLE owned_titles (
 guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, stamp INTEGER NOT NULL,
 PRIMARY KEY(guild,member,code), FOREIGN KEY(guild,code) REFERENCES title_master(guild,code)
);
CREATE TABLE equipped_title (
 guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, PRIMARY KEY(guild,member),
 FOREIGN KEY(guild,member,code) REFERENCES owned_titles(guild,member,code)
);
CREATE TABLE favorite_achievement (
 guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, PRIMARY KEY(guild,member),
 FOREIGN KEY(guild,member,code) REFERENCES achievement_history(guild,member,code)
);
CREATE TABLE favorite_collection (
 guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, PRIMARY KEY(guild,member),
 FOREIGN KEY(guild,member,code) REFERENCES inventory(guild,member,code)
);
CREATE TABLE achievement_queue (
 guild TEXT NOT NULL, member TEXT NOT NULL, error TEXT, PRIMARY KEY(guild,member)
);
CREATE TABLE discovery_rarity (
 guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, rarity INTEGER NOT NULL,
 PRIMARY KEY(guild,member,code)
);
INSERT INTO discovery_rarity SELECT guild,member,code,rarity FROM discoveries JOIN item_master USING(guild,code);
CREATE TRIGGER capture_rarity AFTER INSERT ON discoveries BEGIN
 INSERT INTO discovery_rarity SELECT NEW.guild,NEW.member,NEW.code,rarity FROM item_master
 WHERE guild=NEW.guild AND code=NEW.code;
END;
CREATE INDEX achievements_orders ON shop_orders(guild,member);
CREATE INDEX achievements_drops ON drop_history(guild,member,rarity);
CREATE VIEW achievement_members AS
SELECT guild,member FROM activity_hours
UNION SELECT guild,member FROM xp_players
UNION SELECT guild,member FROM wallets
UNION SELECT guild,member FROM daily_receipts
UNION SELECT guild,member FROM shop_orders
UNION SELECT guild,member FROM discoveries
UNION SELECT guild,member FROM drop_history
UNION SELECT guild,member FROM mission_periods
UNION SELECT guild,member FROM profiles
UNION SELECT guild,member FROM achievement_progress;
INSERT INTO achievement_queue(guild,member) SELECT * FROM achievement_members;
CREATE TRIGGER achievements_activity_hours_INSERT AFTER INSERT ON activity_hours BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_activity_hours_UPDATE AFTER UPDATE ON activity_hours BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_xp_players_INSERT AFTER INSERT ON xp_players BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_xp_players_UPDATE AFTER UPDATE ON xp_players BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_wallets_INSERT AFTER INSERT ON wallets BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_wallets_UPDATE AFTER UPDATE ON wallets BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_daily_receipts_INSERT AFTER INSERT ON daily_receipts BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_shop_orders_INSERT AFTER INSERT ON shop_orders BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_discoveries_INSERT AFTER INSERT ON discoveries BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_drop_history_INSERT AFTER INSERT ON drop_history BEGIN
 INSERT INTO achievement_queue(guild,member) SELECT NEW.guild,NEW.member WHERE NOT EXISTS (SELECT 1 FROM achievement_queue WHERE guild=NEW.guild AND member=NEW.member);
END;
CREATE TRIGGER achievements_mission AFTER INSERT ON mission_completions BEGIN
 INSERT OR IGNORE INTO achievement_queue(guild,member) SELECT guild,member FROM mission_periods WHERE id=NEW.period ON CONFLICT DO NOTHING;
END;
CREATE TRIGGER achievements_products AFTER INSERT ON shop_versions BEGIN
 INSERT OR IGNORE INTO achievement_queue(guild,member) SELECT DISTINCT guild,member FROM discoveries WHERE guild=NEW.guild;
END;
