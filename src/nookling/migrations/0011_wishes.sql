-- 心愿 (n2-alive.md, 6): what a member would like changed in the shared rooms, waiting for the owner's yes.
CREATE TABLE wishes (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    at       REAL NOT NULL,
    member   TEXT NOT NULL,
    what     TEXT NOT NULL,
    why      TEXT NOT NULL DEFAULT '',
    status   TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'granting', 'done', 'failed', 'declined')),
    note     TEXT NOT NULL DEFAULT '',   -- what the owner said with their answer
    answered REAL,
    result   TEXT NOT NULL DEFAULT '',   -- what was done, or why it couldn't be
    told     INTEGER NOT NULL DEFAULT 0  -- she has heard how it went
) STRICT;
