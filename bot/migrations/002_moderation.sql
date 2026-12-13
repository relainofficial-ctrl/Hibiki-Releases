CREATE TABLE mod_config (
    guild TEXT PRIMARY KEY REFERENCES guild_settings(guild_id),
    revision INTEGER NOT NULL,
    settings TEXT NOT NULL
);

CREATE TABLE mod_changes (
    guild TEXT NOT NULL,
    revision INTEGER NOT NULL,
    admin TEXT NOT NULL,
    changed_at INTEGER NOT NULL,
    before_json TEXT NOT NULL,
    after_json TEXT NOT NULL,
    PRIMARY KEY(guild, revision)
);

CREATE TABLE mod_events (
    guild TEXT NOT NULL,
    event TEXT NOT NULL,
    actor TEXT NOT NULL,
    detected_at INTEGER NOT NULL,
    kind TEXT NOT NULL,
    reason TEXT NOT NULL,
    severity INTEGER NOT NULL,
    revision INTEGER NOT NULL,
    applied TEXT NOT NULL,
    planned TEXT NOT NULL,
    executed TEXT NOT NULL DEFAULT 'none',
    result TEXT NOT NULL,
    strike INTEGER NOT NULL,
    PRIMARY KEY(guild, event)
);

CREATE INDEX mod_recent ON mod_events(guild, detected_at DESC);
CREATE INDEX mod_strikes ON mod_events(guild, actor, strike, detected_at);
