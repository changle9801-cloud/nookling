-- The reading list (n2-alive.md, 4): feeds the owner adds, and their newest items, fetched by the app.
CREATE TABLE feeds (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    url     TEXT NOT NULL UNIQUE,
    title   TEXT NOT NULL DEFAULT '',
    added   REAL NOT NULL,
    fetched REAL,                     -- the last try
    error   TEXT NOT NULL DEFAULT ''  -- why the last try failed, if it did
) STRICT;

CREATE TABLE items (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    feed      INTEGER NOT NULL REFERENCES feeds (id) ON DELETE CASCADE,
    url       TEXT NOT NULL,
    title     TEXT NOT NULL,
    summary   TEXT NOT NULL DEFAULT '',
    published REAL NOT NULL,
    fetched   REAL NOT NULL,          -- when the app first saw it
    UNIQUE (feed, url)
) STRICT;
CREATE INDEX items_published ON items (published);
