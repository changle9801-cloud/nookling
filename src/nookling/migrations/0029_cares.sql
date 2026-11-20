-- What she cannot put down: something she did not get to the bottom of, kept until she finds out or lets go (lively.md, 13).
CREATE TABLE cares (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      REAL NOT NULL,
    member  TEXT NOT NULL,
    text    TEXT NOT NULL,                 -- what she wants to know, in her own words
    source  TEXT NOT NULL DEFAULT '',      -- where it came up: the id of a tool, or read
    tries   INTEGER NOT NULL DEFAULT 0,    -- times she went after it and did not find out
    touched REAL NOT NULL,                 -- when it came up, she last went after it, or it last got her going
    status  TEXT NOT NULL DEFAULT 'open',  -- open, settled (she found out), dropped (she let go), faded (nobody did)
    answer  TEXT NOT NULL DEFAULT '',
    closed  REAL NOT NULL DEFAULT 0
) STRICT;
CREATE INDEX cares_member ON cares (member, status);
