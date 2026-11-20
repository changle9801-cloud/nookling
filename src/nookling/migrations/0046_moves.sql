-- Every time one of them goes from one room to another (lively.md, 49). Where each of them is was kept, where she
-- had been was not: asked why they hardly moved, the answer had to be pieced together from what they said they did.
CREATE TABLE moves (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    at        REAL NOT NULL,
    member    TEXT NOT NULL,
    from_room TEXT NOT NULL,
    to_room   TEXT NOT NULL,
    piece     TEXT NOT NULL DEFAULT '', -- the furniture she went to, if she sat down at one
    why       TEXT NOT NULL DEFAULT ''  -- sleep, talk, called…: what took her there, when it was not her own choice
) STRICT;
CREATE INDEX moves_member ON moves (member, at);
