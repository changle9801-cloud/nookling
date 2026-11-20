-- One more kind of thing she cannot put down (lively.md, 24): something she wanted to say to one of the family, who
-- was busy or asleep when she went to say it ('tell'). The kinds are a CHECK, so the table is made again with the
-- new one in it.
CREATE TABLE cares_new (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      REAL NOT NULL,
    member  TEXT NOT NULL,
    text    TEXT NOT NULL,                 -- what she wants to know, in her own words
    source  TEXT NOT NULL DEFAULT '',      -- where it came up: the id of a tool, or read; tell:<member id> for 'tell'
    tries   INTEGER NOT NULL DEFAULT 0,    -- times she went after it and did not find out
    touched REAL NOT NULL,                 -- when it came up, she last went after it, or it last got her going
    status  TEXT NOT NULL DEFAULT 'open',  -- open, settled (she found out), dropped (she let go), faded (nobody did)
    answer  TEXT NOT NULL DEFAULT '',
    closed  REAL NOT NULL DEFAULT 0,
    kind    TEXT NOT NULL DEFAULT 'wonder' CHECK (kind IN ('wonder', 'out', 'back', 'tell'))
) STRICT;
INSERT INTO cares_new (id, at, member, text, source, tries, touched, status, answer, closed, kind)
    SELECT id, at, member, text, source, tries, touched, status, answer, closed, kind FROM cares;
DROP TABLE cares;
ALTER TABLE cares_new RENAME TO cares;
CREATE INDEX cares_member ON cares (member, status);
