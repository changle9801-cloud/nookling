-- What the family remembers (n3-memory.md, 1): one sentence each, with where it came from.
CREATE TABLE memories (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    member      TEXT NOT NULL,                 -- whose memory it is (who learned it); '' for the owner's own notes
    layer       TEXT NOT NULL CHECK (layer IN ('experience', 'knowledge', 'thread')),
    scope       TEXT NOT NULL DEFAULT 'private' CHECK (scope IN ('private', 'family', 'public')),
    text        TEXT NOT NULL,
    about       TEXT NOT NULL DEFAULT '',      -- owner, a member id, or nothing in particular
    topic       TEXT NOT NULL DEFAULT '',      -- interests and open threads: what it is about, in a few words
    stance      INTEGER NOT NULL DEFAULT 0,    -- interests: 1 more of this, -1 less of this
    source      TEXT NOT NULL DEFAULT '',      -- message:<id>, talk:<id>, note:<id>, activity:<id>, owner
    quote       TEXT NOT NULL DEFAULT '',      -- the words it rests on, when it is about the owner
    importance  INTEGER NOT NULL DEFAULT 2 CHECK (importance BETWEEN 1 AND 3),  -- 3: always remembered
    status      TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'stale', 'merged', 'closed')),
    due         REAL,                          -- open threads: when to take it up again
    replaced_by INTEGER,                       -- merged: the memory that says it now
    created     REAL NOT NULL,
    updated     REAL NOT NULL,
    used        REAL,                          -- last brought to mind
    uses        INTEGER NOT NULL DEFAULT 0
) STRICT;
CREATE INDEX memories_member ON memories (member, status);
