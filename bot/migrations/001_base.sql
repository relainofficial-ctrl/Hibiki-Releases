CREATE TABLE guild_settings (
    guild_id TEXT PRIMARY KEY NOT NULL,
    timezone TEXT NOT NULL DEFAULT 'Asia/Tokyo',
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE users (
    guild_id TEXT NOT NULL REFERENCES guild_settings(guild_id),
    user_id TEXT NOT NULL,
    compact INTEGER NOT NULL DEFAULT 0 CHECK (compact IN (0, 1)),
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (guild_id, user_id)
);
