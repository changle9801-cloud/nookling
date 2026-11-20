-- What she felt about something she used, in her own words: her taste, which can change (lively.md, 13).
CREATE TABLE tastes (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    at     REAL NOT NULL,
    member TEXT NOT NULL,
    thing  TEXT NOT NULL,             -- what it was about, as she calls it: a game, an app, a kind of video
    words  TEXT NOT NULL,
    tool   TEXT NOT NULL DEFAULT ''   -- the tool she was using
) STRICT;
CREATE INDEX tastes_member ON tastes (member, at);
