-- Drawing (n4h-drawing.md, 4): every picture a member drew, or tried to.
CREATE TABLE drawings (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    at          REAL NOT NULL,
    member      TEXT NOT NULL,              -- who drew it
    asked_by    TEXT NOT NULL DEFAULT '',   -- who asked for it: a member id, 'owner', or '' (her own idea)
    label       TEXT NOT NULL,              -- its name
    description TEXT NOT NULL,              -- what she said to draw
    ok          INTEGER NOT NULL DEFAULT 0,
    error       TEXT NOT NULL DEFAULT '',   -- why it didn't come out
    file        TEXT NOT NULL DEFAULT '',   -- the picture: a file name under images/
    sticker     TEXT NOT NULL DEFAULT '',   -- the sticker it became, if it did (its id in the library)
    message     INTEGER,                    -- the chat message it was posted with
    note        INTEGER                     -- the note it is in
) STRICT;
CREATE INDEX drawings_member ON drawings (member, at);

-- A note can have a picture: her drawing.
ALTER TABLE notes ADD COLUMN image TEXT NOT NULL DEFAULT '';
