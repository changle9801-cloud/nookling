-- What she has worked out how to do, and how (lively.md, 13). Heard from someone else, it is untried until she has done it.
CREATE TABLE skills (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    member    TEXT NOT NULL,
    what      TEXT NOT NULL,                -- what can be done, in her own words
    how       TEXT NOT NULL,                -- how, so that she can do it again
    place     TEXT NOT NULL DEFAULT '',     -- what she was using when she worked it out
    taught_by TEXT NOT NULL DEFAULT '',     -- who told her, if someone did
    tried     INTEGER NOT NULL DEFAULT 1,   -- 1: she has done it herself; 0: only heard
    status    TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'gone')),
    at        REAL NOT NULL,
    updated   REAL NOT NULL
) STRICT;
CREATE INDEX skills_member ON skills (member, status);
