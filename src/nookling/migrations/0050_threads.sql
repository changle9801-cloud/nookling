-- What she cannot put down becomes something she can carry on with (lively.md, 102): where she got to, what is still
-- in the way, what next, what she waits for before she takes it up again, who else is in it, and how it went so far.
-- A thing she is doing over days is a kind of its own ('doing'), and one she is waiting to take up again is
-- 'paused'. The kinds are a CHECK, so the table is made again with the new one in it.
CREATE TABLE cares_new (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          REAL NOT NULL,
    member      TEXT NOT NULL,
    text        TEXT NOT NULL,                 -- what she wants to know or do, in her own words
    source      TEXT NOT NULL DEFAULT '',      -- where it came up: the id of a tool, or read; tell:<member id> for 'tell'
    tries       INTEGER NOT NULL DEFAULT 0,    -- times she went after it and did not find out
    touched     REAL NOT NULL,                 -- when it came up, she last went after it, or it last got her going
    status      TEXT NOT NULL DEFAULT 'open',  -- open, paused (waiting for something), settled, dropped, faded
    answer      TEXT NOT NULL DEFAULT '',
    closed      REAL NOT NULL DEFAULT 0,
    kind        TEXT NOT NULL DEFAULT 'wonder' CHECK (kind IN ('wonder', 'out', 'back', 'tell', 'doing')),
    progress    TEXT NOT NULL DEFAULT '',      -- where she got to last time
    stuck       TEXT NOT NULL DEFAULT '',      -- what is still in the way
    next        TEXT NOT NULL DEFAULT '',      -- what she would do next
    waits       TEXT NOT NULL DEFAULT '',      -- paused, till: rain, snow, cat, tomorrow, evening, outside, member:<id>
    waits_since REAL NOT NULL DEFAULT 0,
    woke        REAL NOT NULL DEFAULT 0,       -- when what it waited for came
    people      TEXT NOT NULL DEFAULT '[]',    -- JSON: the others in it, by id
    log         TEXT NOT NULL DEFAULT '[]',    -- JSON: [{at, by, text}], how it went so far
    secret      INTEGER NOT NULL DEFAULT 0     -- they said not to tell the owner yet
) STRICT;
INSERT INTO cares_new (id, at, member, text, source, tries, touched, status, answer, closed, kind)
    SELECT id, at, member, text, source, tries, touched, status, answer, closed, kind FROM cares;
DROP TABLE cares;
ALTER TABLE cares_new RENAME TO cares;
CREATE INDEX cares_member ON cares (member, status);
