ALTER TABLE users ADD COLUMN stats_public INTEGER NOT NULL DEFAULT 0 CHECK(stats_public IN (0,1));

CREATE TABLE activity_settings (
    guild TEXT PRIMARY KEY REFERENCES guild_settings(guild_id),
    revision INTEGER NOT NULL,
    config TEXT NOT NULL
);

CREATE TABLE activity_hours (
    guild TEXT NOT NULL, member TEXT NOT NULL, channel TEXT NOT NULL,
    hour_utc INTEGER NOT NULL, first_at INTEGER NOT NULL, last_at INTEGER NOT NULL,
    messages INTEGER NOT NULL, eligible INTEGER NOT NULL,
    seconds INTEGER NOT NULL, active INTEGER NOT NULL,
    joins INTEGER NOT NULL, entries INTEGER NOT NULL, peak INTEGER NOT NULL,
    longest INTEGER NOT NULL, channel_longest INTEGER NOT NULL,
    first_post INTEGER, last_post INTEGER,
    carry_end INTEGER NOT NULL, new_longest INTEGER NOT NULL,
    channel_carry_end INTEGER NOT NULL, channel_new_longest INTEGER NOT NULL,
    PRIMARY KEY(guild,member,hour_utc,channel)
);
CREATE INDEX activity_channel ON activity_hours(guild,channel,hour_utc);
CREATE INDEX activity_latest ON activity_hours(guild,hour_utc);

CREATE TABLE activity_cutoff (
    guild TEXT PRIMARY KEY REFERENCES guild_settings(guild_id),
    stamp INTEGER NOT NULL
);

CREATE TABLE activity_detail (
    guild TEXT NOT NULL, event TEXT NOT NULL, member TEXT NOT NULL,
    channel TEXT NOT NULL, stamp INTEGER NOT NULL, reason TEXT NOT NULL,
    duration INTEGER NOT NULL, valid INTEGER NOT NULL, people INTEGER NOT NULL,
    PRIMARY KEY(guild,event)
);
CREATE INDEX activity_expiry ON activity_detail(guild,stamp);
CREATE INDEX activity_cooldown ON activity_detail(guild,member,valid,stamp);

CREATE TABLE activity_events (
    id TEXT PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL,
    kind TEXT NOT NULL, stamp INTEGER NOT NULL, amount INTEGER NOT NULL, season TEXT NOT NULL
);
CREATE INDEX activity_event_time ON activity_events(guild,stamp);
