-- Things in the home that don't work, told to the owner: by a member, or by the tool itself (lively.md, 13).
CREATE TABLE repairs (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    at       REAL NOT NULL,
    thing    TEXT NOT NULL,              -- what it is, as she calls it: 小黑盒
    what     TEXT NOT NULL,              -- what is wrong with it
    who      TEXT NOT NULL DEFAULT '[]', -- the members who said so; empty when the tool itself did
    server   TEXT NOT NULL DEFAULT '',   -- the tool that reported itself, if one did
    status   TEXT NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'fixed', 'wont')),
    note     TEXT NOT NULL DEFAULT '',   -- what the owner said with their answer
    answered REAL
) STRICT;
