CREATE TABLE content_history (
    guild TEXT NOT NULL REFERENCES guild_settings(guild_id),
    revision INTEGER NOT NULL, digest TEXT NOT NULL, payload TEXT NOT NULL,
    applied_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(guild,revision)
);
CREATE INDEX prestige_rank ON xp_players(guild,length(prestige) DESC,prestige DESC,member);
CREATE INDEX activity_rank ON activity_hours(guild,hour_utc,member,eligible,active);
CREATE INDEX snapshot_page ON season_snapshot(guild,season,metric,place,member);
