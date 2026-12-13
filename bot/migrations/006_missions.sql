CREATE TABLE mission_templates (
    code TEXT PRIMARY KEY, title TEXT NOT NULL, metric TEXT NOT NULL, base INTEGER NOT NULL
);
INSERT INTO mission_templates VALUES ('start','最初の一歩','choice',3);
INSERT INTO mission_templates VALUES ('points','活動ポイント','points',6);
INSERT INTO mission_templates VALUES ('days','活動日数','days',3);
INSERT INTO mission_templates VALUES ('daily','デイリー受取','claims',2);
INSERT INTO mission_templates VALUES ('chat','テキスト交流','choice',8);
INSERT INTO mission_templates VALUES ('voice','ボイス交流','voice',10);
INSERT INTO mission_templates VALUES ('mix','会話の組み合わせ','mixed',12);
INSERT INTO mission_templates VALUES ('steady','着実な活動','points',14);
INSERT INTO mission_templates VALUES ('exchange','交流チャレンジ','choice',16);
INSERT INTO mission_templates VALUES ('variety','自由な交流','mixed',18);
INSERT INTO mission_templates VALUES ('pace','自分のペースで','points',20);
INSERT INTO mission_templates VALUES ('listen','ボイスチャレンジ','voice',15);

CREATE TABLE mission_settings (
    id INTEGER PRIMARY KEY, guild TEXT NOT NULL, kind TEXT NOT NULL, effective INTEGER NOT NULL,
    settings TEXT NOT NULL, admin TEXT NOT NULL, changed_at INTEGER NOT NULL
);
CREATE INDEX mission_config ON mission_settings(guild,kind,effective DESC,id DESC);

CREATE TABLE mission_inputs (
    event TEXT PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL, stamp INTEGER NOT NULL,
    kind TEXT NOT NULL, amount INTEGER NOT NULL, processed INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX mission_pending ON mission_inputs(guild,stamp) WHERE processed=0;
CREATE TABLE mission_legacy (event TEXT PRIMARY KEY);
INSERT INTO mission_legacy SELECT id FROM activity_events WHERE kind IN ('valid_message','valid_voice');
CREATE TRIGGER mission_capture AFTER INSERT ON activity_events
WHEN NEW.kind IN ('valid_message','valid_voice') AND NEW.amount>0
    AND NOT EXISTS(SELECT 1 FROM mission_legacy WHERE event=NEW.id)
BEGIN
    INSERT OR IGNORE INTO mission_inputs(event,guild,member,stamp,kind,amount)
    VALUES(NEW.id,NEW.guild,NEW.member,NEW.stamp,NEW.kind,NEW.amount);
END;

CREATE TABLE daily_receipts (
    guild TEXT NOT NULL, member TEXT NOT NULL, day TEXT NOT NULL, stamp INTEGER NOT NULL,
    streak INTEGER NOT NULL, reward TEXT UNIQUE NOT NULL, PRIMARY KEY(guild,member,day)
);
CREATE TABLE mission_periods (
    id INTEGER PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL, kind TEXT NOT NULL,
    start INTEGER NOT NULL, end INTEGER NOT NULL, messages INTEGER NOT NULL DEFAULT 0,
    voice INTEGER NOT NULL DEFAULT 0, days INTEGER NOT NULL DEFAULT 0, claims INTEGER NOT NULL DEFAULT 0,
    UNIQUE(guild,member,kind,start)
);
CREATE INDEX mission_history ON mission_periods(guild,member,end DESC);
CREATE TABLE mission_days (
    period INTEGER NOT NULL REFERENCES mission_periods(id), day TEXT NOT NULL,
    messages INTEGER NOT NULL DEFAULT 0, voice INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(period,day)
);
CREATE TABLE mission_assignments (
    period INTEGER NOT NULL REFERENCES mission_periods(id), slot INTEGER NOT NULL,
    template TEXT NOT NULL, title TEXT NOT NULL, common INTEGER NOT NULL, metric TEXT NOT NULL,
    goal INTEGER NOT NULL, xp INTEGER NOT NULL, coins INTEGER NOT NULL,
    progress INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(period,slot), UNIQUE(period,template)
);
CREATE TABLE mission_completions (
    period INTEGER NOT NULL, slot INTEGER NOT NULL, stamp INTEGER NOT NULL,
    PRIMARY KEY(period,slot), FOREIGN KEY(period,slot) REFERENCES mission_assignments(period,slot)
);
CREATE TABLE mission_rewards (
    reward TEXT PRIMARY KEY, guild TEXT NOT NULL, member TEXT NOT NULL, kind TEXT NOT NULL,
    period INTEGER, slot INTEGER, stamp INTEGER NOT NULL, attributed INTEGER NOT NULL,
    season TEXT NOT NULL, xp INTEGER NOT NULL, coins INTEGER NOT NULL,
    UNIQUE(period,slot), FOREIGN KEY(period,slot) REFERENCES mission_assignments(period,slot)
);
CREATE INDEX mission_issues ON mission_rewards(guild,kind,stamp);
CREATE TABLE mission_preferences (
    guild TEXT NOT NULL, member TEXT NOT NULL, complete INTEGER NOT NULL DEFAULT 0,
    daily INTEGER NOT NULL DEFAULT 0, available INTEGER NOT NULL DEFAULT 0,
    destination TEXT NOT NULL DEFAULT 'dm', last_day TEXT, PRIMARY KEY(guild,member)
);
CREATE TABLE mission_errors (
    id INTEGER PRIMARY KEY, guild TEXT NOT NULL, stamp INTEGER NOT NULL, operation TEXT NOT NULL, error TEXT NOT NULL
);
