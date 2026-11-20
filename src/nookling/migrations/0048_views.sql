-- What she thinks of things, in her own words (lively.md, 69). Asked, they answered; put to them, they agreed;
-- the permission to say no was written into every prompt and went unused, because nothing of her own stood behind
-- a no. A view is hers once she has said it on two occasions; she can drop it or turn it round.
CREATE TABLE views (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    member  TEXT NOT NULL,
    about   TEXT NOT NULL,              -- what it is about, a few words
    text    TEXT NOT NULL,              -- what she thinks, in her own words (the latest time she said it)
    said    INTEGER NOT NULL DEFAULT 1, -- on how many occasions
    first   REAL NOT NULL,
    last    REAL NOT NULL,
    status  TEXT NOT NULL DEFAULT 'once', -- once | held (said again: hers) | dropped (she let it go or turned it)
    was     INTEGER,                    -- the view of hers this one turned round
    why     TEXT NOT NULL DEFAULT '',   -- why it was dropped
    times   TEXT NOT NULL DEFAULT '[]'  -- JSON: [{at, source, words}] each time she said it
) STRICT;
CREATE INDEX views_member ON views (member, status, last);
