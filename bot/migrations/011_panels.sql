CREATE TABLE permanent_panels (
 id TEXT PRIMARY KEY, guild TEXT NOT NULL, channel TEXT NOT NULL,
 message TEXT UNIQUE, kind TEXT NOT NULL, features TEXT NOT NULL,
 design TEXT NOT NULL, pinned INTEGER NOT NULL, public INTEGER NOT NULL,
 metric TEXT NOT NULL, minutes INTEGER NOT NULL CHECK(minutes BETWEEN 1 AND 1440),
 revision INTEGER NOT NULL, state TEXT NOT NULL, digest TEXT NOT NULL DEFAULT '',
 created INTEGER NOT NULL, updated INTEGER NOT NULL, checked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX panels_by_guild ON permanent_panels(guild,channel);
