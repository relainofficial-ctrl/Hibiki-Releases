CREATE TABLE coin_config (
    guild TEXT PRIMARY KEY REFERENCES guild_settings(guild_id),
    revision INTEGER NOT NULL DEFAULT 0,
    enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)),
    name TEXT NOT NULL DEFAULT 'コイン', unit TEXT NOT NULL DEFAULT 'C', icon TEXT NOT NULL DEFAULT '🪙',
    message_rate INTEGER NOT NULL DEFAULT 3 CHECK(message_rate BETWEEN 0 AND 100000),
    voice_rate INTEGER NOT NULL DEFAULT 1 CHECK(voice_rate BETWEEN 0 AND 100000)
);

CREATE TABLE coin_preferences (
    guild TEXT NOT NULL, member TEXT NOT NULL,
    public INTEGER NOT NULL DEFAULT 0 CHECK(public IN (0,1)),
    notify INTEGER NOT NULL DEFAULT 0 CHECK(notify IN (0,1)),
    PRIMARY KEY(guild,member)
);

CREATE TRIGGER coin_private AFTER UPDATE OF stats_public ON users
WHEN NEW.stats_public=0
BEGIN
    UPDATE coin_preferences SET public=0 WHERE guild=NEW.guild_id AND member=NEW.user_id;
END;

CREATE TABLE wallets (
    guild TEXT NOT NULL, member TEXT NOT NULL,
    balance TEXT NOT NULL, earned TEXT NOT NULL, spent TEXT NOT NULL,
    fraction INTEGER NOT NULL CHECK(fraction BETWEEN 0 AND 59),
    PRIMARY KEY(guild,member)
);

CREATE TABLE coin_queue (
    id INTEGER PRIMARY KEY, event TEXT NOT NULL UNIQUE, guild TEXT NOT NULL, member TEXT NOT NULL,
    stamp INTEGER NOT NULL, season TEXT NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL,
    rate INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','done','disabled','error')),
    attempts INTEGER NOT NULL DEFAULT 0, error TEXT
);
CREATE INDEX coin_work ON coin_queue(guild,state,id);
CREATE INDEX coin_order ON coin_queue(guild,member,id) WHERE state IN ('pending','error');

CREATE TABLE coin_legacy (event TEXT PRIMARY KEY);
INSERT INTO coin_legacy SELECT id FROM activity_events WHERE kind IN ('valid_message','valid_voice');

CREATE TRIGGER coin_capture AFTER INSERT ON activity_events
WHEN NEW.kind IN ('valid_message','valid_voice') AND NEW.amount>0
    AND NOT EXISTS (SELECT 1 FROM coin_legacy WHERE event=NEW.id)
    AND NOT EXISTS (SELECT 1 FROM coin_queue WHERE event=NEW.id)
BEGIN
    INSERT INTO coin_config(guild) VALUES(NEW.guild) ON CONFLICT(guild) DO NOTHING;
    INSERT INTO coin_queue(event,guild,member,stamp,season,kind,amount,rate,state)
    SELECT NEW.id,NEW.guild,NEW.member,NEW.stamp,NEW.season,NEW.kind,NEW.amount,
           CASE NEW.kind WHEN 'valid_message' THEN message_rate ELSE voice_rate END,
           CASE enabled WHEN 1 THEN 'pending' ELSE 'disabled' END
    FROM coin_config WHERE guild=NEW.guild;
END;

CREATE TABLE coin_transactions (
    id INTEGER PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL, reference TEXT NOT NULL,
    direction TEXT NOT NULL CHECK(direction IN ('credit','debit')), source TEXT NOT NULL,
    stamp INTEGER NOT NULL, day TEXT NOT NULL, units TEXT NOT NULL, amount TEXT NOT NULL,
    balance_after TEXT NOT NULL, fraction_after INTEGER NOT NULL CHECK(fraction_after BETWEEN 0 AND 59),
    UNIQUE(guild,reference)
);
CREATE INDEX coin_history ON coin_transactions(guild,member,id DESC);
CREATE INDEX coin_dates ON coin_transactions(guild,day);

CREATE TABLE coin_daily (
    guild TEXT NOT NULL, member TEXT NOT NULL, day TEXT NOT NULL,
    direction TEXT NOT NULL, source TEXT NOT NULL, amount TEXT NOT NULL,
    PRIMARY KEY(guild,member,day,direction,source)
);
CREATE INDEX coin_daily_date ON coin_daily(guild,day);
CREATE TABLE coin_seasons (
    guild TEXT NOT NULL, member TEXT NOT NULL, season TEXT NOT NULL, earned TEXT NOT NULL,
    PRIMARY KEY(guild,member,season)
);
CREATE INDEX coin_season_rank ON coin_seasons(guild,season,length(earned) DESC,earned DESC,member);
CREATE INDEX wallet_balance_rank ON wallets(guild,length(balance) DESC,balance DESC,member);
CREATE INDEX wallet_earned_rank ON wallets(guild,length(earned) DESC,earned DESC,member);
