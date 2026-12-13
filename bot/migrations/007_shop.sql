CREATE TABLE shop_versions (
    guild TEXT NOT NULL, revision INTEGER NOT NULL, settings TEXT NOT NULL,
    pool TEXT NOT NULL, changed_at INTEGER NOT NULL, admin TEXT NOT NULL,
    PRIMARY KEY(guild,revision)
);

CREATE TABLE item_master (
    guild TEXT NOT NULL, code TEXT NOT NULL, name TEXT NOT NULL, description TEXT NOT NULL,
    icon TEXT NOT NULL, asset TEXT NOT NULL, category TEXT NOT NULL, rarity INTEGER NOT NULL CHECK(rarity BETWEEN 0 AND 5),
    recyclable INTEGER NOT NULL, droppable INTEGER NOT NULL, role TEXT, season TEXT NOT NULL,
    retired INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(guild,code), UNIQUE(guild,role)
);
CREATE TABLE shop_products (
    guild TEXT NOT NULL, code TEXT NOT NULL, shop TEXT NOT NULL, price INTEGER NOT NULL,
    discount INTEGER NOT NULL, salvage INTEGER NOT NULL, starts INTEGER NOT NULL, ends INTEGER NOT NULL,
    prestige INTEGER NOT NULL, level INTEGER NOT NULL, selling INTEGER NOT NULL,
    PRIMARY KEY(guild,code), FOREIGN KEY(guild,code) REFERENCES item_master(guild,code),
    CHECK(price>0 AND discount BETWEEN 0 AND 99 AND salvage>=0 AND price*(100-discount)/100>salvage)
);
CREATE TABLE shop_rotation (
    guild TEXT NOT NULL, day TEXT NOT NULL, slot INTEGER NOT NULL, code TEXT NOT NULL,
    PRIMARY KEY(guild,day,slot), UNIQUE(guild,day,code),
    FOREIGN KEY(guild,code) REFERENCES item_master(guild,code)
);
CREATE TABLE inventory (
    guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, qty INTEGER NOT NULL CHECK(qty>=0),
    locked INTEGER NOT NULL DEFAULT 0, updated INTEGER NOT NULL,
    PRIMARY KEY(guild,member,code), FOREIGN KEY(guild,code) REFERENCES item_master(guild,code)
);
CREATE TABLE discoveries (
    guild TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL, first_at INTEGER NOT NULL, method TEXT NOT NULL,
    PRIMARY KEY(guild,member,code), FOREIGN KEY(guild,code) REFERENCES item_master(guild,code)
);
CREATE TABLE equipment (
    guild TEXT NOT NULL, member TEXT NOT NULL, category TEXT NOT NULL, code TEXT NOT NULL,
    PRIMARY KEY(guild,member,category), FOREIGN KEY(guild,member,code) REFERENCES inventory(guild,member,code)
);
CREATE TABLE shop_orders (
    guild TEXT NOT NULL, reference TEXT NOT NULL, member TEXT NOT NULL, code TEXT NOT NULL,
    shop TEXT NOT NULL, paid INTEGER NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(guild,reference), FOREIGN KEY(guild,code) REFERENCES item_master(guild,code)
);
CREATE INDEX shop_floor ON shop_orders(guild,code,paid);
CREATE TABLE salvage_history (
    guild TEXT NOT NULL, reference TEXT NOT NULL, member TEXT NOT NULL, items TEXT NOT NULL,
    total INTEGER NOT NULL, stamp INTEGER NOT NULL, PRIMARY KEY(guild,reference)
);
CREATE TABLE drop_legacy (event TEXT PRIMARY KEY);
INSERT INTO drop_legacy SELECT id FROM activity_events WHERE kind IN ('valid_message','valid_voice');
CREATE TABLE drop_events (
    id INTEGER PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL, event TEXT NOT NULL UNIQUE,
    stamp INTEGER NOT NULL, kind TEXT NOT NULL, amount INTEGER NOT NULL, revision INTEGER,
    seed BLOB NOT NULL, processed INTEGER NOT NULL DEFAULT 0, attempts INTEGER NOT NULL DEFAULT 0,
    results TEXT, error TEXT
);
CREATE INDEX drop_pending ON drop_events(guild,processed,id);
CREATE INDEX drop_errors ON drop_events(guild,member,id) WHERE processed=0 AND error IS NOT NULL;
CREATE TRIGGER queue_drop AFTER INSERT ON activity_events
WHEN NEW.kind IN ('valid_message','valid_voice') AND NEW.amount>0
    AND NOT EXISTS(SELECT 1 FROM drop_legacy WHERE event=NEW.id)
BEGIN
    INSERT OR IGNORE INTO drop_events(guild,member,event,stamp,kind,amount,revision,seed)
    VALUES(NEW.guild,NEW.member,NEW.id,NEW.stamp,NEW.kind,NEW.amount,
          (SELECT max(revision) FROM shop_versions WHERE guild=NEW.guild),randomblob(32));
END;
CREATE TABLE drop_seconds (
    guild TEXT NOT NULL, member TEXT NOT NULL, seconds INTEGER NOT NULL CHECK(seconds BETWEEN 0 AND 599),
    PRIMARY KEY(guild,member)
);
CREATE TABLE drop_history (
    guild TEXT NOT NULL, member TEXT NOT NULL, day TEXT NOT NULL, event TEXT NOT NULL,
    trial INTEGER NOT NULL, code TEXT NOT NULL, rarity INTEGER NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(event,trial), FOREIGN KEY(guild,code) REFERENCES item_master(guild,code)
);
CREATE INDEX drop_cap ON drop_history(guild,member,day);
CREATE TABLE role_sync (
    guild TEXT NOT NULL, member TEXT NOT NULL, role TEXT NOT NULL, wanted INTEGER NOT NULL,
    state TEXT NOT NULL, changed INTEGER NOT NULL, error TEXT, revision INTEGER NOT NULL,
    PRIMARY KEY(guild,member,role)
);
CREATE INDEX role_pending ON role_sync(guild,state,changed);
