CREATE TABLE hibiki_roles (
 guild TEXT NOT NULL, slot TEXT NOT NULL CHECK(slot IN ('admin','mod')),
 role TEXT, scopes TEXT NOT NULL, revision INTEGER NOT NULL,
 PRIMARY KEY(guild,slot), UNIQUE(guild,role)
);
CREATE TABLE hibiki_role_history (
 guild TEXT NOT NULL, slot TEXT NOT NULL, revision INTEGER NOT NULL,
 actor TEXT NOT NULL, stamp INTEGER NOT NULL, previous TEXT NOT NULL, current TEXT NOT NULL,
 PRIMARY KEY(guild,slot,revision)
);
