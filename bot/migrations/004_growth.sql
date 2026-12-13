CREATE TABLE xp_config (
    guild TEXT PRIMARY KEY REFERENCES guild_settings(guild_id),
    revision INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    message_rate INTEGER NOT NULL DEFAULT 15 CHECK(message_rate BETWEEN 0 AND 100000),
    voice_rate INTEGER NOT NULL DEFAULT 5 CHECK(voice_rate BETWEEN 0 AND 100000)
);

CREATE TABLE xp_ledger (
    event TEXT PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL,
    stamp INTEGER NOT NULL, season TEXT NOT NULL, kind TEXT NOT NULL,
    amount INTEGER NOT NULL, rate INTEGER NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','done','disabled','error')),
    units TEXT NOT NULL DEFAULT '0', error TEXT, attempts INTEGER NOT NULL DEFAULT 0,
    processed INTEGER
);
CREATE INDEX xp_queue ON xp_ledger(guild,state,stamp);
CREATE INDEX xp_member ON xp_ledger(guild,member,stamp);

CREATE TABLE xp_legacy (event TEXT PRIMARY KEY);
INSERT INTO xp_legacy SELECT id FROM activity_events WHERE kind IN ('valid_message','valid_voice');

-- Snapshot the rate only on new confirmations.
CREATE TRIGGER xp_capture AFTER INSERT ON activity_events
WHEN NEW.kind IN ('valid_message','valid_voice') AND NEW.amount > 0
    AND NOT EXISTS (SELECT 1 FROM xp_legacy WHERE event=NEW.id)
    AND NOT EXISTS (SELECT 1 FROM xp_ledger WHERE event=NEW.id)
BEGIN
    INSERT INTO xp_config(guild) VALUES(NEW.guild) ON CONFLICT(guild) DO NOTHING;
    INSERT OR IGNORE INTO xp_ledger(event,guild,member,stamp,season,kind,amount,rate,state)
    SELECT NEW.id,NEW.guild,NEW.member,NEW.stamp,NEW.season,NEW.kind,NEW.amount,
           CASE NEW.kind WHEN 'valid_voice' THEN voice_rate ELSE message_rate END,
           CASE enabled WHEN 1 THEN 'pending' ELSE 'disabled' END
    FROM xp_config WHERE guild=NEW.guild;
END;

CREATE TABLE xp_players (
    guild TEXT NOT NULL, member TEXT NOT NULL,
    progress TEXT NOT NULL, prestige TEXT NOT NULL, level INTEGER NOT NULL CHECK(level BETWEEN 1 AND 100),
    automatic INTEGER NOT NULL, curve INTEGER NOT NULL, revision INTEGER NOT NULL,
    PRIMARY KEY(guild,member)
);

-- Each decimal string holds an arbitrary-precision non-negative integer in 1/60 XP.
CREATE TABLE xp_scores (
    guild TEXT NOT NULL, member TEXT NOT NULL, season TEXT NOT NULL, units TEXT NOT NULL,
    PRIMARY KEY(guild,member,season)
);
CREATE INDEX xp_rank ON xp_scores(guild,season,length(units) DESC,units DESC,member);

CREATE TABLE xp_history (
    id INTEGER PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL,
    stamp INTEGER NOT NULL, first_cycle TEXT NOT NULL, last_cycle TEXT NOT NULL,
    automatic INTEGER NOT NULL, remaining TEXT NOT NULL, source TEXT NOT NULL
);
CREATE INDEX xp_history_member ON xp_history(guild,member,id DESC);

CREATE TABLE xp_notifications (
    guild TEXT NOT NULL, member TEXT NOT NULL, mode TEXT NOT NULL, destination TEXT NOT NULL,
    PRIMARY KEY(guild,member)
);
