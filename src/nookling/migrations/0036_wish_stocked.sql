-- 心愿 can now be for a thing (lively.md, 15): the owner puts it in the storage room ('stocked') and she carries it
-- to where she wants it herself, which is when the wish is 'done'. The status list is a CHECK, so the table is
-- made again with the new one in it.
CREATE TABLE wishes_new (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    at       REAL NOT NULL,
    member   TEXT NOT NULL,
    what     TEXT NOT NULL,
    why      TEXT NOT NULL DEFAULT '',
    status   TEXT NOT NULL DEFAULT 'open'
             CHECK (status IN ('open', 'granting', 'stocked', 'done', 'failed', 'declined')),
    note     TEXT NOT NULL DEFAULT '',   -- what the owner said with their answer
    answered REAL,
    result   TEXT NOT NULL DEFAULT '',   -- what was done, or why it couldn't be
    told     INTEGER NOT NULL DEFAULT 0  -- she has heard how it went
) STRICT;
INSERT INTO wishes_new (id, at, member, what, why, status, note, answered, result, told)
    SELECT id, at, member, what, why, status, note, answered, result, told FROM wishes;
DROP TABLE wishes;
ALTER TABLE wishes_new RENAME TO wishes;
