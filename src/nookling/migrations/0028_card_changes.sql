-- What she changed of her own card, and what it said before: a card is where she started, not what she has to stay.
CREATE TABLE card_changes (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    at      REAL NOT NULL,
    member  TEXT NOT NULL,
    field   TEXT NOT NULL,
    before  TEXT NOT NULL,
    after   TEXT NOT NULL,
    why     TEXT NOT NULL DEFAULT '',
    undone  REAL NOT NULL DEFAULT 0     -- when the owner put it back
) STRICT;
CREATE INDEX card_changes_member ON card_changes (member, id);
