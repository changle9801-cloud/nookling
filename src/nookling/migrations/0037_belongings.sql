-- Small things she leaves about the home (lively.md, 16): a book left open, a cup, a note. After ten days every bedroom
-- was still a bed, a desk and a rug, and nothing she had done was anywhere in the home. One row for each thing: who left
-- it, on which piece of furniture and which spot on it, and when it was taken away (kept, so the home knows it was there).
CREATE TABLE belongings (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      REAL NOT NULL,
    member  TEXT NOT NULL,
    piece   TEXT NOT NULL,
    slot    INTEGER NOT NULL,
    what    TEXT NOT NULL,
    form    TEXT NOT NULL,
    color   TEXT NOT NULL DEFAULT '',
    source  TEXT NOT NULL DEFAULT '',
    gone    REAL,
    gone_by TEXT NOT NULL DEFAULT ''
) STRICT;
CREATE INDEX belongings_there ON belongings (gone, piece);
