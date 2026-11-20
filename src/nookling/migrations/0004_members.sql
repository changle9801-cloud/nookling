-- The family: who each member is. The model she runs on is only a pointer: change it and she stays herself.
CREATE TABLE members (
    id            TEXT PRIMARY KEY,           -- m-xxxxxx, kept across exports and imports
    name          TEXT NOT NULL UNIQUE,
    aliases       TEXT NOT NULL DEFAULT '[]', -- JSON list: other names she answers to
    owner_calls   TEXT NOT NULL DEFAULT '',   -- what the owner calls her; empty: her name
    calls_owner   TEXT NOT NULL DEFAULT '',   -- what she calls the owner; empty: the owner's name
    tagline       TEXT NOT NULL DEFAULT '',
    persona       TEXT NOT NULL DEFAULT '',
    style         TEXT NOT NULL DEFAULT '',
    relationships TEXT NOT NULL DEFAULT '',
    examples      TEXT NOT NULL DEFAULT '',   -- one line each
    interests     TEXT NOT NULL DEFAULT '',
    appearance    TEXT NOT NULL DEFAULT '',
    color         TEXT NOT NULL DEFAULT '#d9822b',
    activity      TEXT NOT NULL DEFAULT 'normal' CHECK (activity IN ('low', 'normal', 'high')),
    connection_id INTEGER REFERENCES connections (id) ON DELETE SET NULL,
    model         TEXT NOT NULL DEFAULT '',   -- empty: the connection's model
    at_home       INTEGER NOT NULL DEFAULT 1, -- 0: away for now, and does nothing until she is back
    position      INTEGER NOT NULL DEFAULT 0, -- order in the family list
    created_at    TEXT NOT NULL
) STRICT;
