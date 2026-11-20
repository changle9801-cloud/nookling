-- The house: rooms, doors, floors and furniture, kept as one JSON document (design.md, decision 3).
-- It changes as a whole and is small; ``revision`` goes up with every change, for the page to catch up.
CREATE TABLE house (
    id         INTEGER PRIMARY KEY CHECK (id = 1),
    doc        TEXT NOT NULL,
    revision   INTEGER NOT NULL DEFAULT 1,
    updated_at REAL NOT NULL
) STRICT;
