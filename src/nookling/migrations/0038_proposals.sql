-- 商量 (lively.md, 17): a change to a shared room is first put to the others. One row for each thing put to them: who
-- wants what changed in which room and why, what each of the others said, and how it came out.
CREATE TABLE proposals (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      REAL NOT NULL,
    member  TEXT NOT NULL,
    room    TEXT NOT NULL,
    what    TEXT NOT NULL,
    why     TEXT NOT NULL DEFAULT '',
    status  TEXT NOT NULL DEFAULT 'open'
            CHECK (status IN ('open', 'agreed', 'objected', 'done', 'dropped', 'lapsed')),
    answers TEXT NOT NULL DEFAULT '{}', -- member id -> {"say": "ok" | "no", "words": "...", "at": 0.0}
    closed  REAL,                       -- when it stopped being open
    result  TEXT NOT NULL DEFAULT ''    -- what she then did, in words
) STRICT;
CREATE INDEX proposals_status ON proposals (status, room);
