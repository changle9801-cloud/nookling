-- What happened in a room stays with the room (lively.md, 13).
CREATE TABLE traces (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    at     REAL NOT NULL,
    member TEXT NOT NULL,
    room   TEXT NOT NULL,
    what   TEXT NOT NULL,
    kind   TEXT NOT NULL DEFAULT 'did' CHECK (kind IN ('did', 'left')) -- did: something she did; left: a line left there
) STRICT;
CREATE INDEX traces_room ON traces (room, id);
