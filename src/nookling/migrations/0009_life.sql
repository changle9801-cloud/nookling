-- What the family does on its own (n2-alive.md, 5): every activity, done or not, and what it left behind.
CREATE TABLE activities (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    at       REAL NOT NULL,              -- when it started
    ended    REAL,                       -- when it finished; NULL while she is at it
    member   TEXT NOT NULL,
    action   TEXT NOT NULL,              -- note, chat, share, rest; stopped (the budget, for the whole home)
    status   TEXT NOT NULL DEFAULT 'doing' CHECK (status IN ('doing', 'done', 'failed', 'rest', 'stopped')),
    reason   TEXT NOT NULL DEFAULT '',   -- why she wanted to, in her words; or why it didn't happen
    summary  TEXT NOT NULL DEFAULT '',   -- what came of it, one line for the 动态
    ref      TEXT NOT NULL DEFAULT '',   -- note:<id>, talk:<id>, message:<id>
    present  INTEGER NOT NULL DEFAULT 1, -- the owner was home when it started
    trigger  TEXT NOT NULL DEFAULT '',   -- what made it her turn: time, mentioned, owner back
    cost     REAL NOT NULL DEFAULT 0     -- in the budget's currency, from the ledger
) STRICT;
CREATE INDEX activities_at ON activities (at);

-- Notes a member wrote: thoughts, little pieces of writing; later her reading notes too (N2d).
CREATE TABLE notes (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      REAL NOT NULL,
    member  TEXT NOT NULL,
    kind    TEXT NOT NULL DEFAULT 'note',  -- note, creative, reading
    title   TEXT NOT NULL,
    text    TEXT NOT NULL,
    sources TEXT NOT NULL DEFAULT '[]'      -- JSON: what she read, for reading notes
) STRICT;
CREATE INDEX notes_member ON notes (member, at);

-- Private chats between two members. The owner can read them, and the members know it.
CREATE TABLE talks (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    at       REAL NOT NULL,
    members  TEXT NOT NULL,              -- JSON: [who started it, who she talked to]
    subject  TEXT NOT NULL,
    messages TEXT NOT NULL DEFAULT '[]'  -- JSON: [{member, text, at}]
) STRICT;
