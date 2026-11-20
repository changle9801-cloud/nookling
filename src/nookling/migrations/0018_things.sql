-- Things that change by themselves (living-things.md, 2): one on a piece of furniture, a plant in its pot. Its
-- state is worked out from the time that has passed whenever it is looked at.
CREATE TABLE things (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    piece   TEXT NOT NULL UNIQUE,           -- the piece of furniture it is on
    kind    TEXT NOT NULL,                  -- which kind of thing (a plugin's: "plant")
    room    TEXT NOT NULL DEFAULT '',       -- the room the piece is in, kept in step with the house
    place   TEXT NOT NULL DEFAULT '',       -- that room's name, for saying where it is
    owner   TEXT NOT NULL DEFAULT '',       -- the member it belongs to (she planted it), '' nobody's
    name    TEXT NOT NULL DEFAULT '',       -- what she called it
    state   TEXT NOT NULL DEFAULT '{}',     -- the kind's own, as JSON
    at      REAL NOT NULL                   -- the state is worked out up to this time
) STRICT;
